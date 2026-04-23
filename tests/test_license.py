import unittest
from dataclasses import asdict

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from axpert_platform.backend import license as backend_license


class LicenseVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_public_key_pem = backend_license._PUBLIC_KEY_PEM
        self.private_key = Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key()
        backend_license._PUBLIC_KEY_PEM = self.public_key.public_bytes(
            Encoding.PEM,
            PublicFormat.SubjectPublicKeyInfo,
        )

    def tearDown(self) -> None:
        backend_license._PUBLIC_KEY_PEM = self.original_public_key_pem

    def make_signed_license(
        self,
        signing_key: Ed25519PrivateKey | None = None,
        expires_at: str | None = "2027-12-31T23:59:59Z",
    ) -> dict[str, object]:
        payload = backend_license.LicensePayload(
            licensee="Test User",
            email="test@example.com",
            license_id="LT-TEST-1234",
            issued_at="2026-04-22T00:00:00Z",
            license_type="community",
            max_inverters=3,
            features=["dashboard", "statistics"],
            expires_at=expires_at,
            notes="test fixture",
        )
        signature = (signing_key or self.private_key).sign(payload.canonical_json()).hex()
        return {"payload": asdict(payload), "signature": signature}

    def test_verify_license_data_accepts_matching_keypair(self) -> None:
        status = backend_license.verify_license_data(self.make_signed_license())

        self.assertTrue(status.valid)
        self.assertEqual(status.licensee, "Test User")
        self.assertEqual(
            status.to_dict()["verifier_key_fingerprint"],
            backend_license.verifier_key_fingerprint(),
        )

    def test_verify_license_data_accepts_perpetual_license(self) -> None:
        status = backend_license.verify_license_data(self.make_signed_license(expires_at=None))

        self.assertTrue(status.valid)
        self.assertIsNone(status.expires_at)

    def test_verify_license_data_reports_verifier_fingerprint_for_wrong_key(self) -> None:
        wrong_private_key = Ed25519PrivateKey.generate()

        status = backend_license.verify_license_data(
            self.make_signed_license(signing_key=wrong_private_key)
        )

        self.assertFalse(status.valid)
        self.assertIn("different private key", status.error)
        self.assertIn(backend_license.verifier_key_fingerprint(), status.error)


if __name__ == "__main__":
    unittest.main()
