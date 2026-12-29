import hashlib
import ssl
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CHECKER = Path(__file__).with_name("apk_certificate.py")
CERTIFICATE = b"certificate bytes" * 10
PEM = ssl.DER_cert_to_PEM_cert(CERTIFICATE)
PIN = hashlib.sha256(CERTIFICATE).hexdigest()


class ApkCertificateTest(unittest.TestCase):
    def verify(self, output=PEM, status=0, pin=PIN):
        with tempfile.TemporaryDirectory() as directory:
            signer = Path(directory) / "apksigner"
            signer.write_text(
                "#!/bin/sh\n"
                'test "$#" = 3 && test "$1" = verify || exit 2\n'
                'test "$2" = --print-certs-pem && test "$3" = test.apk || exit 2\n'
                'printf "%s" "$SIGNER_OUTPUT"\n'
                'exit "$SIGNER_STATUS"\n',
                encoding="ascii",
            )
            signer.chmod(0o700)
            pin_file = Path(directory) / "release.sha256"
            if pin is not None:
                pin_file.write_text(pin, encoding="ascii")
            return subprocess.run(
                [sys.executable, str(CHECKER), "test.apk", str(pin_file)],
                env={"PATH": directory, "SIGNER_OUTPUT": output, "SIGNER_STATUS": str(status)},
                capture_output=True,
                text=True,
                check=False,
            )

    def test_hashes_the_certificate_even_if_the_displayed_digest_differs(self):
        output = "V2 Signer: certificate SHA-256 digest: " + "0" * 64 + "\n" + PEM
        result = self.verify(output, pin=f"  {PIN.upper()}\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_a_mismatched_release_pin(self):
        result = self.verify(pin="0" * 64)
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not match the release pin", result.stderr)

    def test_rejects_a_missing_pin_file(self):
        result = self.verify(pin=None)
        self.assertEqual(result.returncode, 1)
        self.assertIn("APK certificate verification failed", result.stderr)

    def test_rejects_an_unverified_apk_even_if_the_tool_printed_a_certificate(self):
        result = self.verify(status=1)
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature", result.stderr)

    def test_rejects_missing_malformed_or_multiple_certificates(self):
        for output in ("", "Signer #1 certificate SHA-256 digest: " + "0" * 64, PEM[:-10], PEM * 2):
            with self.subTest(output=output):
                result = self.verify(output)
                self.assertEqual(result.returncode, 1)
                self.assertIn("exactly one", result.stderr)


if __name__ == "__main__":
    unittest.main()
