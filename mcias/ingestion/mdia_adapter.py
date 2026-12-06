"""Opt-in MDIA evidence intake. This path can never approve a claim."""
import hashlib
import io
import json
import math
import os
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from mcias.ingestion.quarantine import item
from mcias.ingestion.schemas import Extraction, ExtractedRecord, Locator

MDIA_COMMIT = "05568a781e17da6ad36315e31cbc12e58c6c583d"
ARCHIVE_SHA256 = "75f31966808a56431d073b5750548c645c4ad744a1561237c84f51bf828302ca"
MODELS = {
    "ara.traineddata": "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729",
    "eng.traineddata": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_RESULT_BYTES = 8 * 1024 * 1024
MAX_PAGES = 12

class MdiaUnavailable(RuntimeError):
    """A safe, redacted adapter failure. Callers must retain the original."""

def _read_pinned(path, digest, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise MdiaUnavailable("MDIA kit entry must be a regular file")
        contents = stream.read(limit + 1)
    if len(contents) > limit or hashlib.sha256(contents).hexdigest() != digest:
        raise MdiaUnavailable("MDIA kit checksum mismatch")
    return contents

def _install_kit(kit, work):
    archive = _read_pinned(kit / "mdia-source.tar", ARCHIVE_SHA256, 2 * 1024 * 1024)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as source:
        for member in source:
            # A trusted archive is pinned by digest; still disallow links/devices/endpoints.
            name = Path(member.name)
            if name.is_absolute() or name.parts[:1] != ("mdia-source",) or ".." in name.parts:
                raise MdiaUnavailable("MDIA kit entry invalid")
            if not (member.isdir() or member.isreg()):
                raise MdiaUnavailable("MDIA kit entry type invalid")
            source.extract(member, path=work, filter="data")
    tessdata = work / "tessdata"
    tessdata.mkdir()
    for name, digest in MODELS.items():
        content = _read_pinned(kit / "tessdata" / name, digest, 12 * 1024 * 1024)
        (tessdata / name).write_bytes(content)
    return tessdata

def _memory_backed_workspace():
    if sys.platform != "linux":
        return False
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        before, separator, after = line.partition(" - ")
        if separator and before.split()[4] == "/dev/shm" and after.split()[0] == "tmpfs":
            return True
    return False

def _result_for(data, kit):
    if not _memory_backed_workspace():
        raise MdiaUnavailable("MDIA requires a Linux memory-backed workspace")
    executable = shutil.which("tesseract", path="/usr/bin:/bin")
    if not executable:
        raise MdiaUnavailable("local Tesseract is unavailable")
    worker = Path(__file__).with_name("mdia_worker.py").resolve()
    # The original is already preserved by the ingestion store. Plaintext worker data
    # and mutable OCR caches are in a private, short-lived memory-backed directory.
    with tempfile.TemporaryDirectory(prefix="mcias-mdia-", dir="/dev/shm") as name:
        work = Path(name)
        tessdata = _install_kit(kit, work)
        env = {
            "PATH": "/usr/bin:/bin", "HOME": name, "TMPDIR": name,
            "TESSDATA_PREFIX": str(tessdata), "MDIA_TESSERACT_CMD": executable,
            "MDIA_OCR_ENGINE": "tesseract", "OMP_THREAD_LIMIT": "1",
            "LC_ALL": "C.UTF-8",
        }
        output = work / "output.json"
        with output.open("wb") as stream:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-B", str(worker), name, str(MAX_PAGES)],
                stdin=subprocess.PIPE, stdout=stream, stderr=subprocess.DEVNULL,
                close_fds=True, start_new_session=True, env=env,
            )
            try:
                proc.communicate(data, timeout=22)
            except subprocess.TimeoutExpired as exc:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                raise MdiaUnavailable("local MDIA exceeded time limit") from exc
            if proc.returncode != 0 or not 0 < output.stat().st_size <= MAX_RESULT_BYTES:
                raise MdiaUnavailable("local MDIA worker rejected input or prerequisites")
        return json.loads(output.read_bytes())

def _confidence(value):
    return (
        not isinstance(value, bool) and isinstance(value, (int, float)) and
        math.isfinite(value) and 0 <= value <= 1
    )

def _box(value):
    return (
        isinstance(value, list) and len(value) == 4 and
        all(_confidence(coordinate) for coordinate in value) and
        value[0] <= value[2] and value[1] <= value[3]
    )

def _to_intake(payload, document_digest):
    source = payload["source"]
    pages = source["pages"]
    if (payload.get("schema_version") != "1.0" or source["sha256"] != document_digest
            or type(pages) is not int or not 1 <= pages <= MAX_PAGES):
        raise MdiaUnavailable("MDIA evidence does not identify the original PDF")
    page_info = payload["page_info"]
    if (len(page_info) != pages or any(type(p["page"]) is not int for p in page_info)
            or {p["page"] for p in page_info} != set(range(1, pages + 1))):
        raise MdiaUnavailable("MDIA page coverage is invalid")
    evidence_by_document = {}
    suspect = {p["page"] for p in page_info if p.get("warnings") or p.get("method") == "none"}
    documents_seen = set()
    for doc in payload["documents"]:
        if (doc["document_id"] in documents_seen or not doc["pages"] or
                any(type(no) is not int or not 1 <= no <= pages for no in doc["pages"])):
            raise MdiaUnavailable("MDIA document provenance is invalid")
        documents_seen.add(doc["document_id"])
        if (doc.get("requires_human_review") or
                doc.get("processing_status") not in (None, "completed")):
            suspect.update(doc["pages"])
        for evidence in doc["evidence"]:
            no = evidence["page"]
            if type(no) is not int or not 1 <= no <= pages:
                raise MdiaUnavailable("MDIA evidence page is out of range")
            key = (doc["document_id"], evidence["id"])
            if key in evidence_by_document:
                raise MdiaUnavailable("MDIA evidence id is duplicated")
            evidence_by_document[key] = evidence
            boxes = evidence.get("bboxes")
            if (evidence.get("document_id") != doc["document_id"] or no not in doc["pages"]
                    or not _box(evidence.get("bbox")) or not isinstance(boxes, list)
                    or not boxes or not all(_box(box) for box in boxes)
                    or not _confidence(evidence.get("confidence"))):
                suspect.add(no)
        def check_fields(node):
            if isinstance(node, list):
                for value in node:
                    check_fields(value)
            elif isinstance(node, dict):
                if "evidence_id" in node and node.get("raw") is not None:
                    no = node.get("page")
                    ev = evidence_by_document.get((doc["document_id"], node["evidence_id"]))
                    if type(no) is not int or no not in doc["pages"]:
                        suspect.update(doc["pages"])
                    elif (not ev or ev["page"] != no or ev.get("matched_text") != node["raw"]
                          or not _confidence(node.get("confidence"))
                          or node["confidence"] < 0.70 or node.get("verification") == "needs_review"):
                        suspect.add(no)
                for value in node.values():
                    check_fields(value)
        check_fields({key: value for key, value in doc.items() if key not in ("evidence", "warnings")})
    # Preserve the full upstream extraction and all uncertainty. Its sensitive content
    # is protected by the existing per-field ingestion permissions, never a locator.
    envelope = {
        "adapter": "mdia", "upstream_commit": MDIA_COMMIT, "source_sha256": document_digest,
        "coordinate_system": "page-normalized x0,y0,x1,y1, origin top-left",
        "result": payload,
    }
    serialized = json.dumps(envelope, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    extraction = Extraction(format="pdf", units_total=pages)
    extraction.records.append(ExtractedRecord(Locator("file", 1), {"mdia_evidence": serialized}, 0.0))
    for no in range(1, pages + 1):
        # Even well-formed evidence remains pending human review: the upstream
        # workflow has not passed the invoice release gate.
        extraction.quarantined.append(item(
            "MDIA evidence uncertain; human review required" if no in suspect
            else "MDIA extraction is not qualified for automatic financial import",
            "page", no,
        ))
    return extraction

def parse(data: bytes) -> Extraction:
    if not isinstance(data, bytes) or not data.startswith(b"%PDF-") or len(data) > MAX_DOCUMENT_BYTES:
        raise MdiaUnavailable("invalid MDIA PDF input")
    name = os.environ.get("MCIAS_MDIA_BUNDLE")
    if not name or not Path(name).is_absolute():
        raise MdiaUnavailable("MDIA bundle not configured")
    try:
        return _to_intake(_result_for(data, Path(name)), hashlib.sha256(data).hexdigest())
    except MdiaUnavailable:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, tarfile.TarError) as exc:
        raise MdiaUnavailable("local MDIA extraction could not be verified") from exc
