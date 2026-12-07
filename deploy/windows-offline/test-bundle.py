#!/usr/bin/env python3
"""Standalone offline packaging checks; no Docker, database or sockets."""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def command(*args, success=True):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert (result.returncode == 0) == success, result.stdout + result.stderr
    return result.stdout + result.stderr


def test(commit, assets, digest):
    with tempfile.TemporaryDirectory(prefix="mcias-windows-test-") as tmp:
        tmp = Path(tmp)
        output = tmp / "pilot.tar.gz"
        build = ("python3", str(HERE / "build-kit.py"), "--commit", commit, "--assets", str(assets))
        assert "manifest does not match" in command(*build, "--asset-manifest-sha256", "0"*64,
                                                     "--out", str(output), success=False)
        printed = command(*build, "--asset-manifest-sha256", digest, "--out", str(output)).split()[0]
        with output.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == printed
        with tarfile.open(output) as archive:
            archive.extractall(tmp, filter="data")
        root = tmp / "mcias-windows-offline"
        assert (root / "COMMIT").read_text().strip() == commit
        assert (root / "mcias/mcias/app.py").is_file()
        assert not (root / "mcias/.env").exists()
        launch = ("bash", str(root / "run-pilot.sh"))
        command("bash", "-n", str(root / "run-pilot.sh"))
        assert "expected commit differ" in command(*launch, "0"*40, success=False)
        malicious = root / "mcias" / ".env"
        malicious.write_text("MCIAS_TEST_DATABASE_URL=never-read-me\n")
        assert "not match bundle manifest" in command(*launch, commit, success=False)
        malicious.unlink()
        app = root / "mcias/mcias/app.py"
        app.write_bytes(app.read_bytes() + b"\n# intentional integrity test\n")
        assert "FAILED" in command(*launch, commit, success=False)
        assert "FileExistsError" in command(*build, "--asset-manifest-sha256", digest, "--out", str(output), success=False)
        print("PASS: provenance pin, archive digest, path inventory, Bash syntax, commit mismatch, injected file, altered source, no overwrite.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--asset-manifest-sha256", required=True)
    args = parser.parse_args()
    test(args.commit, args.assets, args.asset_manifest_sha256)
