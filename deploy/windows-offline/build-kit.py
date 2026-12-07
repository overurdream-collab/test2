#!/usr/bin/env python3
"""Build owner-only WSL transport media from exact Git objects and pinned local assets."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import re
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
PINS = {
    "mdia/mdia-source.tar": "75f31966808a56431d073b5750548c645c4ad744a1561237c84f51bf828302ca",
    "mdia/tessdata/ara.traineddata": "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729",
    "mdia/tessdata/eng.traineddata": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
    "mdia/tessdata/LICENSE": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
}
LOCK = "docs/commercial-readiness/mdia-linux-x86_64-py312.lock"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def build(commit, assets, expected_manifest_sha, output):
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or git("rev-parse", commit + "^{commit}").decode().strip() != commit:
        raise ValueError("expected full Git commit")
    if not re.fullmatch(r"[a-f0-9]{64}", expected_manifest_sha):
        raise ValueError("expected independently trusted SHA256 of the original asset manifest")
    manifest = (assets / "SHA256SUMS").read_bytes()
    if sha(manifest) != expected_manifest_sha:
        raise ValueError("trusted asset manifest does not match")
    entries = {}
    for line in manifest.decode("ascii").splitlines():
        expected, name = line.split("  ", 1)
        if name in entries or not re.fullmatch(r"[a-f0-9]{64}", expected):
            raise ValueError("invalid or duplicate asset entry")
        entries[name] = expected
    files = {"COMMIT": (commit + "\n").encode()}
    subsets = ["mcias", "alembic", "alembic.ini", "pyproject.toml", "LICENSE", "LICENSE_SCOPE.md",
               "THIRD_PARTY_NOTICES.md", LOCK, "deploy/windows-offline"]
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit, "--", *subsets))) as archive:
        for header in archive:
            if header.isdir():
                continue
            if not header.isfile() or any(part.startswith(".") for part in PurePosixPath(header.name).parts):
                raise ValueError(f"unsafe member in source archive: {header.name}")
            name = header.name.removeprefix("deploy/windows-offline/") if header.name.startswith("deploy/windows-offline/") else "mcias/" + header.name
            files[name] = archive.extractfile(header).read()
    if {"run-pilot.sh", "Start-MciasOffline.ps1", "README_AR.md", "mcias/" + LOCK} - files.keys():
        raise ValueError("expected Windows packaging scripts and lock file in exact commit")
    wheel_names = {name for name in entries if re.fullmatch(r"wheelhouse/[a-zA-Z0-9_.+\-]+\.whl", name)}
    if not wheel_names:
        raise ValueError("expected hash-locked Linux wheelhouse")
    for name in sorted(PINS.keys() | wheel_names):
        path = assets / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"absent or symbolic asset: {name}")
        data = path.read_bytes()
        if sha(data) != entries.get(name) or name in PINS and entries[name] != PINS[name]:
            raise ValueError(f"bad SHA256 for {name}")
        files[name] = data
    files["SHA256SUMS"] = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(files.items())).encode()
    with output.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as archive:
            for name, data in sorted(files.items()):
                header = tarfile.TarInfo(f"mcias-windows-offline/{name}")
                header.mode = 0o644
                header.size = len(data)
                archive.addfile(header, io.BytesIO(data))
    with output.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"{digest}  {output.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--assets", type=Path, required=True, help="existing private MCIAS owner kit")
    parser.add_argument("--asset-manifest-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.commit, args.assets, args.asset_manifest_sha256, args.out)
