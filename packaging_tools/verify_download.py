"""Compare the downloaded payload with the original build manifest."""
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manifest = (root/"dist"/"SHA256SUMS.txt").read_bytes()
if (root/"verified"/"SHA256SUMS.txt").read_bytes() != manifest:
    raise SystemExit("Manifest changed during transfer")
digest,name = manifest.decode("ascii").split()
if sha256((root/"verified"/name).read_bytes()).hexdigest() != digest:
    raise SystemExit("Downloaded package checksum mismatch")
print("Downloaded package verified",name,digest)
