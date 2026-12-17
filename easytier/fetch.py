"""Download the release matching the build container's CPU."""
import hashlib
import io
import platform
import urllib.request
import zipfile
from pathlib import Path

VERSION = "v2.6.4"
SHA256 = {
    "aarch64": "f533ec25a7ea714e09f645615012200278058525795cc3bb690ff011aec1a70f",
    "x86_64": "61b659eaedba658fa66fe47d17e1426cdd77e5d02fa15fed447bb4357c09dfd6",
}


def extract(data, arch, dest):
    if hashlib.sha256(data).hexdigest() != SHA256[arch]:
        raise ValueError("EasyTier release checksum mismatch")
    dest.mkdir(exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in ("easytier-core", "easytier-cli", "easytier-web-embed"):
            target = dest / name
            target.write_bytes(archive.read(f"easytier-linux-{arch}/{name}"))
            target.chmod(0o755)


if __name__ == "__main__":
    arch = platform.machine()
    url = (f"https://github.com/EasyTier/EasyTier/releases/download/{VERSION}/"
           f"easytier-linux-{arch}-{VERSION}.zip")
    with urllib.request.urlopen(url, timeout=120) as response:
        extract(response.read(), arch, Path("/out"))
