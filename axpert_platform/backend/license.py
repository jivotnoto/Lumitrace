"""Lumitrace licence verification for the backend.

This module uses only the public key — the private key is never
needed on the server.  Licence files are stored in the data directory
as ``license.json``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Ed25519 public key for licence verification
# ---------------------------------------------------------------------------

_PUBLIC_KEY_PEM = b"""\
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAufWHLVnFgjItTWes+VP66UuX4pw9sBkRKJV/5Y/qcWI=
-----END PUBLIC KEY-----
"""


# ---------------------------------------------------------------------------
# Licence data
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LicensePayload:
    licensee: str = ""
    email: str = ""
    license_id: str = ""
    issued_at: str = ""
    license_type: str = "personal"
    max_inverters: int = 1
    features: list[str] = field(default_factory=list)
    expires_at: str | None = None
    notes: str = ""

    def canonical_json(self) -> bytes:
        d = asdict(self)
        return json.dumps(d, sort_keys=True, separators=(",", ":")).encode()

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> LicensePayload:
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class LicenseStatus:
    valid: bool = False
    licensee: str = ""
    email: str = ""
    license_id: str = ""
    license_type: str = ""
    issued_at: str = ""
    expires_at: str | None = None
    max_inverters: int = 0
    features: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["verifier_key_fingerprint"] = verifier_key_fingerprint()
        return data


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def verifier_key_fingerprint() -> str:
    """Return a stable fingerprint for the embedded verifier public key."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key

        key = load_pem_public_key(_PUBLIC_KEY_PEM)
        if not isinstance(key, Ed25519PublicKey):
            return "invalid-public-key"
        raw_key = key.public_bytes(Encoding.Raw, PublicFormat.Raw)
        return f"sha256:{hashlib.sha256(raw_key).hexdigest()}"
    except Exception:
        return "unavailable"


def _verify_signature(payload: LicensePayload, signature_hex: str) -> bool:
    """Return True if the Ed25519 signature is valid for the payload."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import load_pem_public_key

        key = load_pem_public_key(_PUBLIC_KEY_PEM)
        if not isinstance(key, Ed25519PublicKey):
            return False
        sig_bytes = bytes.fromhex(signature_hex)
        key.verify(sig_bytes, payload.canonical_json())
        return True
    except Exception:
        return False


def verify_license_data(data: dict[str, Any]) -> LicenseStatus:
    """Verify a licence dict (already parsed from JSON)."""
    try:
        payload_dict = data.get("payload", {})
        signature = data.get("signature", "")
        payload = LicensePayload.from_dict(payload_dict)
    except Exception as exc:
        return LicenseStatus(error=f"Invalid licence data: {exc}")

    if not _verify_signature(payload, signature):
        fingerprint = verifier_key_fingerprint()
        return LicenseStatus(
            error=(
                "Signature verification failed — licence is invalid, tampered, "
                f"or signed with a different private key. Backend verifier: {fingerprint}"
            )
        )

    # Expiry check
    if payload.expires_at:
        try:
            expires = datetime.fromisoformat(payload.expires_at.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) > expires:
                return LicenseStatus(
                    valid=False,
                    licensee=payload.licensee,
                    email=payload.email,
                    license_id=payload.license_id,
                    license_type=payload.license_type,
                    issued_at=payload.issued_at,
                    expires_at=payload.expires_at,
                    error=f"Licence expired on {payload.expires_at}",
                )
        except ValueError:
            pass

    return LicenseStatus(
        valid=True,
        licensee=payload.licensee,
        email=payload.email,
        license_id=payload.license_id,
        license_type=payload.license_type,
        issued_at=payload.issued_at,
        expires_at=payload.expires_at,
        max_inverters=payload.max_inverters,
        features=payload.features,
    )


# ---------------------------------------------------------------------------
# File operations
# ---------------------------------------------------------------------------

class LicenseManager:
    """Manages the licence file on disk."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "license.json"
        self._status: LicenseStatus | None = None

    @property
    def license_path(self) -> Path:
        return self._path

    def load(self) -> LicenseStatus:
        """Load and verify the licence file.  Caches the result."""
        if not self._path.exists():
            self._status = LicenseStatus(error="No licence installed")
            _LOGGER.info("No licence file found at %s", self._path)
            return self._status
        try:
            data = json.loads(self._path.read_text())
        except (json.JSONDecodeError, OSError) as exc:
            self._status = LicenseStatus(error=f"Cannot read licence: {exc}")
            _LOGGER.warning("Failed to read licence file: %s", exc)
            return self._status

        self._status = verify_license_data(data)
        if self._status.valid:
            _LOGGER.info(
                "Valid licence: %s (%s) — %s — expires %s",
                self._status.licensee,
                self._status.license_id,
                self._status.license_type,
                self._status.expires_at or "never",
            )
        else:
            _LOGGER.warning("Invalid licence: %s", self._status.error)
        return self._status

    def install(self, license_json: str) -> LicenseStatus:
        """Install a new licence from JSON string.  Validates before saving."""
        try:
            data = json.loads(license_json)
        except json.JSONDecodeError as exc:
            return LicenseStatus(error=f"Invalid JSON: {exc}")

        status = verify_license_data(data)
        if not status.valid:
            return status

        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data, indent=2))
        self._status = status
        _LOGGER.info("Licence installed: %s (%s)", status.licensee, status.license_id)
        return status

    def current_status(self) -> LicenseStatus:
        """Return cached status, or load from disk."""
        if self._status is None:
            return self.load()
        return self._status

    def remove(self) -> None:
        """Remove the installed licence."""
        if self._path.exists():
            self._path.unlink()
        self._status = LicenseStatus(error="No licence installed")
        _LOGGER.info("Licence removed")
