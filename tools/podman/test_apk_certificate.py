import hashlib
from pathlib import Path
import ssl
import subprocess
import unittest
from unittest.mock import patch

from apk_certificate import certificate_sha256


class ApkCertificateTest(unittest.TestCase):
    def fingerprint(self, output, status=0):
        result = subprocess.CompletedProcess([], status, stdout=output)
        with patch("apk_certificate.subprocess.run", return_value=result) as run:
            digest = certificate_sha256("apksigner", Path("test.apk"))
            self.assertEqual(run.call_args.args[0], ["apksigner", "verify", "--print-certs-pem", "test.apk"])
            return digest

    def test_hashes_the_certificate_even_if_the_displayed_digest_differs(self):
        certificate = b"certificate bytes" * 10
        output = "V2 Signer: certificate SHA-256 digest: " + "0" * 64 + "\n"
        output += ssl.DER_cert_to_PEM_cert(certificate)
        self.assertEqual(self.fingerprint(output), hashlib.sha256(certificate).hexdigest())

    def test_rejects_an_unverified_apk_even_if_the_tool_printed_a_certificate(self):
        with self.assertRaisesRegex(ValueError, "signature"):
            self.fingerprint(ssl.DER_cert_to_PEM_cert(b"certificate"), status=1)

    def test_rejects_missing_malformed_or_multiple_certificates(self):
        pem = ssl.DER_cert_to_PEM_cert(b"certificate")
        for output in ("", "Signer #1 certificate SHA-256 digest: " + "0" * 64, pem[:-10], pem * 2):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "exactly one"):
                self.fingerprint(output)
