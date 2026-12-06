"""Synthetic-only tests for the local MDIA -> ReaderAgent -> Palermo evidence path."""
import errno
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw, ImageFont

from mcias.ingestion import mdia_adapter
from mcias.ingestion.reader_agent import read
from mcias.ingestion.palermo.palermo_1 import review

def _synthetic_invoice(scanned=False):
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(612, 792))
    rows = (
        "INVOICE",
        "Invoice No: TEST-008",
        "Patient Name: Synthetic Fixture",
        "Description                  Qty              Unit Price                Total",
        "Consultation                2                    50.00                     100.00",
        "Total Amount: 100.00 USD",
    )
    if scanned:
        raster = Image.new("RGB", (1224, 1584), "white")
        draw = ImageDraw.Draw(raster)
        font = ImageFont.load_default(size=40)
        for i, line in enumerate(rows):
            draw.text((100, 128 + i * 65), line, fill="black", font=font)
        pdf.drawImage(ImageReader(raster), 0, 0, 612, 792)
    else:
        for i, line in enumerate(rows):
            pdf.drawString(55, 710 - i * 24, line)
    pdf.save()
    return output.getvalue()

def test_native_remains_default_and_other_formats_unchanged(monkeypatch):
    monkeypatch.delenv("MCIAS_PDF_READER", raising=False)
    document = _synthetic_invoice()
    assert "text" in read(document, "synthetic.pdf").records[0].values
    monkeypatch.setenv("MCIAS_PDF_READER", "mdia")
    assert read(b"claim,amount\na,10\n", "batch.csv").records[0].values["amount"] == "10"
    monkeypatch.delenv("MCIAS_MDIA_BUNDLE", raising=False)
    with pytest.raises(mdia_adapter.MdiaUnavailable, match="not configured"):
        read(document, "synthetic.pdf")

def test_evidence_bound_to_original_and_never_an_automatic_financial_decision():
    digest = "a" * 64
    payload = {
        "schema_version": "1.0", "source": {"sha256": digest, "pages": 1},
        "page_info": [{"page": 1}],
        "documents": [{
            "document_id": "d", "pages": [1],
            "evidence": [{
                "id": "e", "document_id": "d", "page": 1, "bbox": [0.1, 0.2, 0.3, 0.4],
                "bboxes": [[0.1, 0.2, 0.3, 0.4]], "confidence": 0.98, "matched_text": "12.50",
            }],
            "invoice_items": [{
                "total": {"raw": "12.50", "value": 12.5, "evidence_id": "e", "page": 1, "confidence": 0.98},
            }],
        }],
    }
    with pytest.raises(mdia_adapter.MdiaUnavailable, match="original PDF"):
        mdia_adapter._to_intake(payload, "b" * 64)
    extraction = mdia_adapter._to_intake(payload, digest)
    assert extraction.complete
    assert review(extraction)["status"] == "review_required"
    assert not extraction.units_processed
    again = json.loads(extraction.records[0].values["mdia_evidence"])
    assert again["result"] == payload
    payload["documents"][0]["evidence"][0]["bbox"] = [-0.1, 0.2, 0.3, 0.4]
    assert "uncertain" in mdia_adapter._to_intake(payload, digest).quarantined[0]["reason"]

def test_offline_guard_blocks_ipv4_ipv6_dns_socket_syscalls():
    if sys.platform != "linux":
        pytest.skip("production MDIA worker only supports a guarded Linux host")
    code = """
import errno, socket
from mcias.ingestion.mdia_worker import deny_network
deny_network()
for family in (socket.AF_INET, socket.AF_INET6, socket.AF_UNIX):
    try:
        socket.socket(family, socket.SOCK_STREAM)
    except OSError as err:
        assert err.errno == errno.EPERM
    else:
        raise AssertionError('offline worker created a socket')
"""
    subprocess.run([sys.executable, "-B", "-c", code], check=True, timeout=5)

def test_corrupt_source_bundle_does_not_fall_back(monkeypatch, tmp_path):
    (tmp_path / "mdia-source.tar").write_bytes(b"not the pinned archive")
    monkeypatch.setenv("MCIAS_PDF_READER", "mdia")
    monkeypatch.setenv("MCIAS_MDIA_BUNDLE", str(tmp_path))
    with pytest.raises(mdia_adapter.MdiaUnavailable):
        read(_synthetic_invoice(), "synthetic.pdf")

@pytest.mark.parametrize("scanned", [False, True])
def test_real_mdIA_pdf_to_reader_and_palermo(monkeypatch, scanned):
    bundle = os.getenv("MCIAS_TEST_MDIA_BUNDLE")
    if not bundle:
        pytest.skip("pinned offline MDIA test kit is not installed")
    monkeypatch.setenv("MCIAS_PDF_READER", "mdia")
    monkeypatch.setenv("MCIAS_MDIA_BUNDLE", bundle)
    file_data = _synthetic_invoice(scanned)
    intake = read(file_data, "synthetic.pdf")
    record = json.loads(intake.records[0].values["mdia_evidence"])
    assert record["source_sha256"] == hashlib.sha256(file_data).hexdigest()
    assert record["result"]["page_info"][0]["method"] == ("ocr" if scanned else "text-layer")
    evidence = [ev for doc in record["result"]["documents"] for ev in doc["evidence"]]
    assert evidence and all(ev["page"] == 1 and ev["confidence"] > 0 for ev in evidence)
    assert all(ev["bbox"] for ev in evidence)
    assert review(intake)["status"] == "review_required"
    assert intake.complete

def test_real_mdIA_transaction_preserves_encrypted_original_and_quarantine(monkeypatch, tmp_path):
    bundle = os.getenv("MCIAS_TEST_MDIA_BUNDLE")
    if not bundle:
        pytest.skip("pinned offline MDIA test kit is not installed")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from mcias.claim_batches import stage, BatchConflict
    from mcias.ingestion.orchestrator import ingest
    from mcias.ingestion.review import decide
    from mcias.models import Base, Organization, User, SourceFile
    from mcias.models_ingestion import ExtractedSourceRecord, IngestionDocument, QuarantineItem
    from mcias.storage import EncryptedStore

    monkeypatch.setenv("MCIAS_PDF_READER", "mdia")
    monkeypatch.setenv("MCIAS_MDIA_BUNDLE", bundle)
    monkeypatch.setenv("MCIAS_ENVIRONMENT", "development")
    monkeypatch.setenv("MCIAS_MALWARE_SCAN", "disabled")
    db_engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(db_engine)
    data = _synthetic_invoice()
    store = EncryptedStore(str(tmp_path), b"k" * 32)
    with Session(db_engine) as db:
        org = Organization(name="MDIA synthetic test")
        user = User(username="mdia_fixture_reviewer", password_hash="fixture")
        db.add_all([org, user])
        db.flush()
        user.organization_id = org.id
        db.commit()
        result = ingest(db, store, org.id, user.id, "synthetic.pdf", data)
        assert result["status"] == "review_required"
        assert result["manifest"]["complete"]
        original = db.get(SourceFile, db.get(IngestionDocument, result["document_id"]).source_id)
        assert store.get(original.storage_key, original.sha256) == data
        evidence = db.query(ExtractedSourceRecord).one()
        assert json.loads(evidence.values["mdia_evidence"])["source_sha256"] == original.sha256
        item = db.query(QuarantineItem).one()
        assert item.locator == {"kind": "page", "index": 1}
        with pytest.raises(BatchConflict, match="incomplete or quarantined"):
            stage(db, user, result["document_id"])
        decision = decide(db, user, result["job_id"], item.id, "acknowledge", "Synthetic invoice reviewed manually")
        assert decision["job_status"] == "review_required"

def test_api_review_identifies_quarantine_and_denies_ungranted_evidence(monkeypatch, tmp_path):
    bundle = os.getenv("MCIAS_TEST_MDIA_BUNDLE")
    if not bundle:
        pytest.skip("pinned offline MDIA test kit is not installed")
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool
    from mcias.app import app, get_db
    from mcias.models import Base, Organization, User, Permission, Role, RolePermission, UserRole, SessionToken

    for key, value in {
        "MCIAS_PDF_READER": "mdia", "MCIAS_MDIA_BUNDLE": bundle,
        "MCIAS_ENVIRONMENT": "development", "MCIAS_MALWARE_SCAN": "disabled",
        "MCIAS_STORAGE_DIR": str(tmp_path), "MCIAS_STORAGE_KEY": "6b" * 32,
    }.items():
        monkeypatch.setenv(key, value)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    tokens = {"own": "synthetic-mdia-tenant-a", "other": "synthetic-mdia-tenant-b"}
    with Session(engine) as db:
        for suffix in tokens:
            db.add(Organization(id=f"org-{suffix}", name=f"MDIA test org {suffix}"))
        db.add(Role(id="mdia-reviewer", code="reviewer"))
        db.flush()
        for suffix, token in tokens.items():
            db.add(User(id=f"user-{suffix}", organization_id=f"org-{suffix}", username=suffix, password_hash="synthetic"))
            db.flush()
            db.add(UserRole(user_id=f"user-{suffix}", role_id="mdia-reviewer"))
            db.add(SessionToken(user_id=f"user-{suffix}", token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                expires_at=datetime.now(timezone.utc) + timedelta(minutes=15)))
        for code in ("ingestion.upload", "ingestion.read", "ingestion.review"):
            db.add(Permission(id=code, code=code))
            db.flush()
            db.add(RolePermission(role_id="mdia-reviewer", permission_id=code))
        db.commit()

    def isolated_db():
        with Session(engine) as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides, get_db, isolated_db)
    own = {"Authorization": "Bearer " + tokens["own"]}
    foreign = {"Authorization": "Bearer " + tokens["other"]}
    with TestClient(app) as client:
        uploaded = client.post("/api/v1/ingestion/uploads?filename=synthetic.pdf",
                               content=_synthetic_invoice(), headers=own)
        assert uploaded.status_code == 200
        assert uploaded.json()["status"] == "review_required"
        url = "/api/v1/ingestion/jobs/" + uploaded.json()["job_id"]
        quarantine = client.get(url + "/quarantine", headers=own)
        assert quarantine.status_code == 200
        item, = quarantine.json()["items"]
        assert item["id"] and item["locator"] == {"kind": "page", "index": 1}
        assert "Synthetic Fixture" not in quarantine.text
        assert client.get(url + "/quarantine", headers=foreign).status_code == 403
        assert client.get(url + "/records", headers=own).status_code == 403
        with Session(engine) as db:
            permission = "medical_fields.mdia_evidence.read"
            assert db.scalar(select(Permission).where(Permission.code == permission)) is None
            db.add(Permission(id=permission, code=permission))
            db.flush()
            db.add(RolePermission(role_id="mdia-reviewer", permission_id=permission))
            db.commit()
        evidence = client.get(url + "/records", headers=own)
        assert evidence.status_code == 200
        assert "mdia_evidence" in evidence.json()["records"][0]["values"]
        assert client.get(url + "/records", headers=foreign).status_code == 403
        reviewed = client.post(url + "/quarantine/" + item["id"] + "/review",
                               json={"decision": "acknowledge", "rationale": "Synthetic source reviewed by a human."},
                               headers=own)
        assert reviewed.status_code == 200 and reviewed.json()["job_status"] == "review_required"
    engine.dispose()

def test_arabic_raster_produces_arabic_source_evidence(monkeypatch):
    bundle = os.getenv("MCIAS_TEST_MDIA_BUNDLE")
    if not bundle:
        pytest.skip("pinned offline MDIA test kit is not installed")
    from PIL import features
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not font_path.is_file() or not features.check("raqm"):
        pytest.skip("Arabic raster fixture requires local DejaVu Sans and RAQM")
    raster = Image.new("RGB", (1224, 1584), "white")
    draw = ImageDraw.Draw(raster)
    font = ImageFont.truetype(str(font_path), size=68)
    for i, row in enumerate(("فاتورة طبية", "رقم الفاتورة: ١٢٣٤", "اسم المريض: عينة اصطناعية", "الإجمالي: ١٠٠")):
        draw.text((1100, 150 + 110 * i), row, fill="black", font=font, anchor="ra", direction="rtl")
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(612, 792))
    pdf.drawImage(ImageReader(raster), 0, 0, 612, 792)
    pdf.save()
    monkeypatch.setenv("MCIAS_PDF_READER", "mdia")
    monkeypatch.setenv("MCIAS_MDIA_BUNDLE", bundle)
    intake = read(output.getvalue(), "synthetic-arabic.pdf")
    result = json.loads(intake.records[0].values["mdia_evidence"])["result"]
    assert result["page_info"][0]["method"] == "ocr"
    evidence = [e for d in result["documents"] for e in d["evidence"]]
    assert any(any("\u0621" <= char <= "\u064a" for char in e["text"]) for e in evidence)
    assert review(intake)["status"] == "review_required"
