"""Synthetic coverage for selective MIC workflow improvements; no original artifacts."""
from io import BytesIO
from pathlib import Path
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from mcias.app import app
from mcias.claim_batches import stage, resume
from mcias.claim_normalization import FIELDS
from mcias.claim_template_g4 import render_claim_template
from mcias.ingestion.orchestrator import ingest
from mcias.models import Base, Organization, Permission, Role, RolePermission, User
from mcias.models_claims import ClaimEntry
from mcias.report_exports_g7 import render_xlsx
from mcias.reporting_g7 import ReportBlocked
from mcias.storage import EncryptedStore
from tests.test_g7_reporting import frozen
from tests.test_g8_executive_http import auth, seed_executive


@pytest.mark.parametrize("language,is_rtl", [("ar", True), ("en", False)])
def test_empty_template_passes_g2_and_g4_without_loss(tmp_path, language, is_rtl):
    generated = render_claim_template(language)
    workbook = load_workbook(BytesIO(generated))
    sheet = workbook.active
    assert bool(sheet.sheet_view.rightToLeft) is is_rtl
    assert workbook.sheetnames == [sheet.title]
    assert tuple(cell.value for cell in sheet[1]) == FIELDS
    assert sheet.max_row == 1
    assert sheet.column_dimensions["B"].number_format == "@"
    sheet.append(["SYN-A", "000001", "SYN-P", "SYN-S", "2026-01-10", "10.0200", "USD"])
    file = BytesIO()
    workbook.save(file)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        org = Organization(name="SYN template")
        db.add(org)
        db.flush()
        user = User(username="template_synthetic", password_hash="fixture", organization_id=org.id)
        db.add(user)
        db.commit()
        store = EncryptedStore(str(tmp_path), b"a"*32)
        result = ingest(db, store, org.id, user.id, "synthetic.xlsx", file.getvalue())
        assert result["status"] == "extracted"
        batch = stage(db, user, result["document_id"])
        assert resume(db, user, batch.id)["imported_count"] == 1
        assert resume(db, user, batch.id)["imported_count"] == 1
        row = db.scalar(select(ClaimEntry))
        assert row.beneficiary_token == "000001"
        assert str(row.claimed_amount) == "10.0200"
        assert row.currency == "USD"
        assert row.source_locator["row"] == 2
        assert row.source_values["service_date"] == "2026-01-10"
    engine.dispose()


def test_review_register_identity_state_and_no_source_value_leak():
    for report, expected in [(frozen(), ("64.00", "136.00")),
                             (frozen(override_events=[]), (None, None))]:
        output = render_xlsx(report, include_review_register=True)
        book = load_workbook(BytesIO(output), data_only=False)
        assert book.sheetnames == ["Executive Summary", "Approved", "Held for review"]
        current = book["Approved" if expected[0] else "Held for review"]
        other = book["Held for review" if expected[0] else "Approved"]
        assert current["B1"].value == report.fingerprint
        assert other.max_row == 2
        assert (current["D3"].value, current["E3"].value) == expected
        assert all(cell.data_type != "f" for sheet in book for row in sheet for cell in row)
        assert "token-one" not in str([cell.value for row in current for cell in row])
        assert "synthetic-test-only" not in str([cell.value for row in current for cell in row])
    report.dataset["rows"][0]["payable"] = "10"
    with pytest.raises(ReportBlocked, match="integrity"):
        render_xlsx(report, include_review_register=True)


@pytest.fixture
def http(tmp_path, monkeypatch):
    url = "sqlite+pysqlite:///"+str(tmp_path/"port.sqlite")
    snapshot, _ = seed_executive(url)
    engine = create_engine(url)
    with Session(engine) as db:
        edit = Permission(code="claims.import")
        export = Permission(code="reports.export")
        db.add_all([edit, export])
        db.flush()
        for role in db.scalars(select(Role)):
            db.add(RolePermission(role_id=role.id, permission_id=export.id))
            if role.code == "exec_test_analyst":
                db.add(RolePermission(role_id=role.id, permission_id=edit.id))
        db.commit()
    engine.dispose()
    monkeypatch.setenv("MCIAS_DATABASE_URL", url)
    with TestClient(app) as client:
        yield client, snapshot


def test_catalog_and_report_route_permissions_are_enforced_on_server(http):
    client, snapshot = http
    owner, summary, stranger = (auth(client, role) for role in ("owner", "summary", "foreign"))
    template = "/api/v1/claims/templates/claims.xlsx"
    assert client.get(template).status_code == 401
    assert client.get(template, headers=summary).status_code == 403
    accepted = client.get(template, headers=owner)
    assert accepted.status_code == 200
    assert "no-store" in accepted.headers["cache-control"]
    assert load_workbook(BytesIO(accepted.content)).active.max_row == 1
    report = f"/api/v1/reports/snapshots/{snapshot}/excel"
    assert client.get(report + "?include_review_register=true", headers=summary).status_code == 403
    assert client.get(report + "?include_review_register=true", headers=stranger).status_code == 404
    preserved = client.get(report + "?lang=en", headers=summary)
    assert load_workbook(BytesIO(preserved.content)).sheetnames == ["Executive Summary"]
    accepted = client.get(report + "?lang=en&include_review_register=true", headers=owner)
    assert accepted.status_code == 200
    book = load_workbook(BytesIO(accepted.content))
    assert book["Approved"].max_row == 42
    assert book["Held for review"].max_row == 2


def test_migration_does_not_disable_active_application_logger():
    command = """from logging import getLogger
from alembic import command
from alembic.config import Config
logger = getLogger("mcias.worker.audit")
assert not logger.disabled
command.upgrade(Config("alembic.ini", output_buffer=__import__("io").StringIO()), "head", sql=True)
assert not logger.disabled
"""
    # This SQL-only check must not inherit the workspace server's live CI target.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("MCIAS_")}
    env.update(MCIAS_ENVIRONMENT="development", MCIAS_TEST_DATABASE_URL="postgresql+psycopg://a@localhost/no_connection")
    result = subprocess.run([sys.executable, "-c", command], cwd=Path(__file__).resolve().parents[1],
        env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
