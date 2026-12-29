"""Verify an APK and fingerprint its single signing certificate."""

import argparse
import hashlib
from pathlib import Path
import re
import ssl
import subprocess


def certificate_sha256(apksigner: str, apk: Path) -> str:
    result = subprocess.run(
        [apksigner, "verify", "--print-certs-pem", str(apk)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError("an APK signature could not be verified")

    # Build Tools 37 changed the signer labels. Both versions export the certificate as PEM.
    certificates = re.findall(
        r"^-----BEGIN CERTIFICATE-----\n(?:[A-Za-z0-9+/=]+\n)+-----END CERTIFICATE-----$",
        result.stdout,
        re.MULTILINE,
    )
    if len(certificates) != 1:
        raise ValueError("expected exactly one APK signing certificate")
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificates[0])).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("pin", type=Path)
    args = parser.parse_args()
    try:
        expected = args.pin.read_text(encoding="ascii").strip().lower()
        if certificate_sha256("apksigner", args.apk) != expected:
            parser.exit(1, "The APK signing certificate does not match the release pin.\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"APK certificate verification failed: {error}\n")
