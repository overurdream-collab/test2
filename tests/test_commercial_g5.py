"""Synthetic G4 -> G5 -> G6 pilot; no institution policy or production activation."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import hmac
from importlib.util import spec_from_file_location, module_from_spec
import io
import json
import os
import secrets
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from mcias.audit_agents import AGENTS
from mcias.audit_invoice_evidence import verify_marked_gross_proof
from mcias.audit_authorization import verify_registered_policy
from mcias.audit_engine import AuditPolicy, PolicyBlocked, evaluate
from mcias.audit_policy_lifecycle import enroll_grant
from mcias.audit_service import fingerprint_policy, run_audit
from mcias.claim_batches import attach, resume, stage
from mcias.governance_g6 import GovernanceBlocked, append_event, open_case
from mcias.ingestion.orchestrator import ingest
from mcias.models import Base, SourceFile, Organization, Permission, Role, RolePermission, SessionToken, User, UserRole
from mcias.models_audit import AuditSnapshot
from mcias.models_claims import ClaimEntry, ClaimXlsxMapping
from mcias.models_governance_g6 import GovernanceCase
from mcias.models_ingestion import IngestionDocument
from mcias.reporting_g7 import create_snapshot, freeze_batch
from mcias.models_reference import BeneficiaryCategory, BeneficiaryEnrollment, ContractVersion, ProviderTariff
from mcias.palermo2 import verify
from mcias.storage import EncryptedStore

D = Decimal
POLICY = AuditPolicy("SYN-POLICY", "YER", "HALF_UP", 2,
                     ("exclusion", "tariff", "cap", "copay"),
                     D("20"), D("80"), D("10"), D("100"), approved=True)


def _check(auth_policy, calculation):
    from types import SimpleNamespace
    claim = SimpleNamespace(id="SYN-CLAIM", claimed_amount=D("200"),
                            extracted_record_id="source", currency="YER")
    findings = [{"agent": agent, "status": "pass", "reference": {
        "contract": "contract", "eligibility": "enrollment"}.get(agent)} for agent in AGENTS]
    return verify(claim, findings, calculation, policy=auth_policy)


def _golden():
    return evaluate(D("200"), "YER", POLICY, eligible=True, evidence_complete=True,
                    source_id="source", contract_id="contract",
                    beneficiary_enrollment_id="enrollment")


def _resign(calculation):
    # The snapshot's unkeyed integrity checksum alone cannot confirm policy compliance.
    payload = {k: v for k, v in calculation.items() if k != "fingerprint"}
    return {**payload, "fingerprint": sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()}


@pytest.mark.parametrize("change,issue", [
    ("repeated", "deduction_order_mismatch"),
    ("running", "deduction_running_balance_mismatch"),
    ("rate", "policy_deduction_mismatch"),
    ("contract", "contract_evidence_mismatch"),
    ("enrollment", "enrollment_evidence_mismatch"),
    ("policy", "policy_id_mismatch"),
])
def test_g5_reconciles_against_policy_and_source_references(change, issue):
    calc = _golden()
    assert _check(POLICY, calc)["status"] == "verified"
    steps = calc["deductions"]
    if change == "repeated":
        steps[2]["rule"] = "tariff"
    elif change == "running":
        steps[0]["remaining"] = "195.00"
    elif change == "rate":
        steps[-1].update(deduction="20.00", remaining="60.00")
        calc.update(total_deduction="140.00", payable="60.00")
    elif change == "contract":
        calc["contract_id"] = "other"
    elif change == "enrollment":
        calc["enrollment_id"] = "other"
    else:
        calc["policy_id"] = "other"
    result = _check(POLICY, _resign(calc))
    assert result["status"] == "held"
    assert issue in result["issues"]


def _grant_permissions(db, user, *codes):
    role = Role(code=f"SYN-ROLE-{user.username}")
    db.add(role)
    db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    for code in codes:
        permission = db.scalar(select(Permission).where(Permission.code == code))
        if permission is None:
            permission = Permission(code=code)
            db.add(permission)
            db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))


def _request(db, user, method, path, **kwargs):
    from fastapi.testclient import TestClient
    from mcias.app import app, get_db, get_settings
    from mcias.config import Settings

    token = secrets.token_hex(32)
    db.add(SessionToken(user_id=user.id, token_hash=sha256(token.encode()).hexdigest(),
                        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
    db.commit()

    def http_db():
        with Session(db.bind) as http_session:
            yield http_session

    prior = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = http_db
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite:///unused.db", bootstrap_token="synthetic", environment="development")
    try:
        client = TestClient(app)
        return client.request(method, path, headers={"Authorization": "Bearer " + token}, **kwargs)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prior)


@pytest.mark.parametrize("scenario", ["standard", "duplicate", "no_enrollment", "tariff_mismatch",
                                        "overlapping_contracts", "invoice_gross", "invoice_net", "invoice_amount_conflict",
                                        "invoice_service_conflict", "invoice_missing", "invoice_ambiguous",
                                        "invoice_original_corrupt", "invoice_basis_conflict",
                                        "invoice_unknown_basis", "invoice_missing_store", "invoice_legacy_snapshot",
                                        "invoice_mapped_gross", "invoice_mapped_net", "invoice_mapped_bad_pin",
                                        "invoice_mapped_ambiguous", "invoice_reaudit_linked",
                                        "invoice_reaudit_unlinked", "invoice_same_policy",
                                        "invoice_same_policy_wrong_document", "invoice_same_policy_pg"])
def test_synthetic_document_audit_human_review(tmp_path, monkeypatch, scenario):
    monkeypatch.setenv("MCIAS_ENVIRONMENT", "development")
    monkeypatch.setenv("MCIAS_MALWARE_SCAN", "disabled")
    key = secrets.token_hex(32)
    monkeypatch.setenv("MCIAS_G5_POLICY_VERIFICATION_KEY", key)
    native_pg = scenario.endswith("_pg")
    admin = None
    if native_pg:
        url = os.getenv("MCIAS_TEST_DATABASE_URL")
        if not url:
            pytest.skip("PostgreSQL CI required for the native re-audit guard and race")
        schema = "g5_reaudit_" + uuid4().hex
        admin = create_engine(url)
        with admin.begin() as connection:
            connection.execute(text(f"CREATE SCHEMA {schema}"))
        engine = create_engine(url, connect_args={"options": f"-c search_path={schema}"})
    else:
        engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(engine, checkfirst=not native_pg)
        if native_pg:
            from alembic.migration import MigrationContext
            from alembic.operations import Operations
            migration_file = Path(__file__).resolve().parents[1] / "alembic/versions/0021_g5_evidence_reaudit.py"
            spec = spec_from_file_location("g5_evidence_migration", migration_file)
            migration = module_from_spec(spec)
            spec.loader.exec_module(migration)
            with engine.begin() as connection:
                migration.install_guard(Operations(MigrationContext.configure(connection)))
        with Session(engine, expire_on_commit=False) as db:
            org = Organization(name="SYN institution")
            db.add(org)
            db.flush()
            auditor = User(username="SYN-auditor", password_hash="not-a-login", organization_id=org.id)
            reviewer = User(username="SYN-reviewer", password_hash="not-a-login", organization_id=org.id)
            db.add_all([auditor, reviewer])
            db.flush()
            _grant_permissions(db, auditor, "claims.read", "policies.approve", "governance.propose", "governance.reaudit")
            _grant_permissions(db, reviewer, "policies.review", "governance.approve", "governance.review")

            dates = {"effective_from": date(2026, 1, 1), "effective_until": date(2027, 1, 1)}
            category = BeneficiaryCategory(organization_id=org.id, code="SYN", description="Synthetic")
            contract = ContractVersion(organization_id=org.id, provider_code="SYN-P",
                                       version=1, status="approved", **dates)
            db.add_all([category, contract])
            db.flush()
            if scenario != "no_enrollment":
                db.add(BeneficiaryEnrollment(organization_id=org.id, beneficiary_token="SYN-M",
                                             category_id=category.id, **dates))
            if scenario == "overlapping_contracts":
                db.add(ContractVersion(organization_id=org.id, provider_code="SYN-P",
                                       version=2, status="approved", **dates))
            db.add(ProviderTariff(contract_id=contract.id, service_code="SYN-S", currency="YER",
                                  amount=D("99") if scenario == "tariff_mismatch" else POLICY.tariff))
            db.commit()
            digest = fingerprint_policy(POLICY)
            signature = hmac.new(key.encode(), "|".join(
                (org.id, digest, auditor.id, reviewer.id)).encode(), sha256).hexdigest()
            grant = dict(organization_id=org.id, policy_id=POLICY.policy_id,
                         policy_fingerprint=digest, approver_id=auditor.id, reviewer_id=reviewer.id,
                         signature=signature)
            is_reaudit = scenario.startswith("invoice_reaudit_")
            if scenario in ("invoice_gross", "invoice_net"):
                response = _request(db, auditor, "POST", "/api/v1/audit-policies/grants", json=grant)
                assert response.status_code == 201
            else:
                enroll_grant(db, actor=auditor, **grant)
            authorization = verify_registered_policy(db, organization_id=org.id, policy_fingerprint=digest)
            key = secrets.token_bytes(32)
            directory = str(tmp_path / "store")
            store = EncryptedStore(directory, key)
            monkeypatch.delenv("MCIAS_STORAGE_KEY", raising=False)
            monkeypatch.delenv("MCIAS_STORAGE_DIR", raising=False)
            if scenario != "invoice_missing_store":
                monkeypatch.setenv("MCIAS_STORAGE_KEY", key.hex())
                monkeypatch.setenv("MCIAS_STORAGE_DIR", directory)
            header = b"claim_reference,beneficiary_token,provider_code,service_code,service_date,claimed_amount,currency"
            row = b"SYN-C,SYN-M,SYN-P,SYN-S,2026-10-10,200.1250,YER"
            invoice_case = scenario.startswith("invoice_")
            basis = {"invoice_net": b"NET", "invoice_mapped_net": b"NET", "invoice_legacy_snapshot": b"NET", "invoice_unknown_basis": b"UNSPECIFIED"}.get(scenario, b"GROSS")
            if invoice_case:
                row = row.replace(b"200.1250", b"200.0000")
                header += b",invoice_reference,amount_basis"
                row += b",SYN-INV," + basis
            source = header + b"\n" + row + b"\n"
            if scenario == "duplicate":
                source += b"SYN-C,SYN-M,SYN-P,SYN-S,2026-10-10,100.0000,YER\n"
            mapped = scenario.startswith("invoice_mapped_")
            filename = "synthetic.csv"
            if mapped:
                from openpyxl import Workbook
                names = header.decode().split(",")
                aliases = ["المرجع", "العضو", "المزود", "الخدمة", "تاريخ الخدمة", "المبلغ", "العملة"]
                mapped_names = aliases + names[-2:]
                cells = row.decode().split(",")
                if scenario == "invoice_mapped_ambiguous":
                    mapped_names.append("claimed_amount")
                    cells.append("1.00")
                workbook = Workbook()
                workbook.active.append(mapped_names)
                workbook.active.append(cells)
                buffer = io.BytesIO()
                workbook.save(buffer)
                source = buffer.getvalue()
                filename = "synthetic.xlsx"
            imported = ingest(db, store, org.id, auditor.id, filename, source)
            assert imported["status"] == "extracted"
            assert imported["sha256"] == sha256(source).hexdigest()
            if mapped:
                batch = stage(db, auditor, imported["document_id"], expected_job_id=imported["job_id"],
                              columns={"1": dict(zip(names[:7], aliases, strict=True))})
            else:
                batch = stage(db, auditor, imported["document_id"])
            assert resume(db, auditor, batch.id)["status"] == "imported"
            if scenario == "invoice_mapped_bad_pin":
                # Out-of-band mutation fixture: ORM prevents ordinary mapping edits.
                db.execute(update(ClaimXlsxMapping).where(ClaimXlsxMapping.batch_id == batch.id)
                           .values(sha256="0" * 64))
                db.commit()
            entry = db.scalar(select(ClaimEntry).where(ClaimEntry.batch_id == batch.id)
                              .order_by(ClaimEntry.claimed_amount.desc()))
            assert entry.source_locator["row"] == 2
            assert entry.claimed_amount == D("200.0000" if invoice_case else "200.1250")
            attachment = attach(db, auditor, entry.id, imported["document_id"])
            same_policy = scenario.startswith("invoice_same_policy")
            if invoice_case and scenario != "invoice_missing" and not same_policy:
                invoice_row = row
                if scenario == "invoice_amount_conflict":
                    invoice_row = invoice_row.replace(b"200.0000", b"199.9999")
                if scenario == "invoice_service_conflict":
                    invoice_row = invoice_row.replace(b"SYN-S,", b"SYN-X,")
                if scenario == "invoice_basis_conflict":
                    invoice_row = invoice_row.replace(b"GROSS", b"NET")
                invoice_file = header + b",receipt_marker\n" + invoice_row + b",SYN-FIRST\n"
                if scenario == "invoice_ambiguous":
                    invoice_file += invoice_row + b",SYN-SECOND\n"
                invoice = ingest(db, store, org.id, auditor.id, "synthetic-invoice.csv", invoice_file)
                assert invoice["status"] == "extracted"
                attachment = attach(db, auditor, entry.id, invoice["document_id"])
                if scenario == "invoice_original_corrupt":
                    document = db.get(IngestionDocument, invoice["document_id"])
                    encrypted = db.get(SourceFile, document.source_id)
                    (store.root / encrypted.storage_key).write_bytes(b"damaged ciphertext")
            if scenario == "invoice_legacy_snapshot":
                # This is deliberately a fixture for the pre-provenance state:
                # G5 treated NET as GROSS, marking the ordinary math verified.
                old = AuditSnapshot(organization_id=org.id, claim_id=entry.id,
                    policy_id=POLICY.policy_id, policy_fingerprint=digest, calculation=_golden(),
                    findings={"agents": []}, verification={"status": "verified"}, created_by=auditor.id)
                db.add(old)
                db.commit()
                case = open_case(db, auditor, old.id)
                append_event(db, auditor, case.id, "propose", {"reason_code": "SYN_PILOT"})
                with pytest.raises(GovernanceBlocked, match="invoice amount basis is unverified"):
                    append_event(db, reviewer, case.id, "approve", {})
                with pytest.raises(PolicyBlocked, match="no verified gross invoice basis"):
                    run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization)
                return
            snapshot = run_audit(
                db, auditor, entry.id, POLICY, verified_authorization=authorization,
            )
            if same_policy:
                assert snapshot.calculation["status"] == "held"
                assert snapshot.calculation["payable"] is None
                baseline = create_snapshot(db, reviewer, batch.id)
                invoice_file = header + b",receipt_marker\n" + row + b",SYN-RECEIPT\n"
                invoice = ingest(db, store, org.id, auditor.id, "synthetic-late-invoice.csv", invoice_file)
                assert invoice["status"] == "extracted"
                case = open_case(db, auditor, snapshot.id)
                append_event(db, reviewer, case.id, "hold", {})
                wrong_doc = scenario.endswith("wrong_document")
                objection = append_event(db, auditor, case.id, "object", {},
                    evidence_document_id=imported["document_id"] if wrong_doc else invoice["document_id"])
                requested = append_event(db, auditor, case.id, "request_reaudit", {})
                with pytest.raises(PolicyBlocked, match="not accessible"):
                    run_audit(db, reviewer, entry.id, POLICY, verified_authorization=authorization,
                              reaudit_request_id=requested.id)
                with pytest.raises(PolicyBlocked, match="not accessible"):
                    run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization,
                              reaudit_request_id=objection.id)
                with pytest.raises(PolicyBlocked, match="verified independent GROSS invoice"):
                    run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization,
                              reaudit_request_id=requested.id)
                new_attachment = attach(db, auditor, entry.id, invoice["document_id"])
                if wrong_doc:
                    with pytest.raises(PolicyBlocked, match="match the objection evidence"):
                        run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization,
                                  reaudit_request_id=requested.id)
                    assert db.scalars(select(AuditSnapshot)).all() == [snapshot]
                    return
                if native_pg:
                    gate = Barrier(2)
                    claim_id, actor_id, request_id = entry.id, auditor.id, requested.id

                    def execute_request():
                        with Session(engine, expire_on_commit=False) as concurrent:
                            actor = concurrent.get(User, actor_id)
                            concurrent.execute(text("SET LOCAL statement_timeout = '12s'"))
                            gate.wait(timeout=5)
                            return run_audit(concurrent, actor, claim_id, POLICY,
                                             verified_authorization=authorization,
                                             reaudit_request_id=request_id).id

                    with ThreadPoolExecutor(max_workers=2) as workers:
                        attempts = [workers.submit(execute_request) for _ in range(2)]
                        left, right = (f.result(timeout=15) for f in attempts)
                    assert left == right
                    fresh = db.get(AuditSnapshot, left)
                else:
                    fresh = run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization,
                                      reaudit_request_id=requested.id)
                assert fresh.id != snapshot.id and fresh.policy_fingerprint == snapshot.policy_fingerprint
                assert fresh.reaudit_request_id == requested.id
                assert fresh.verification["status"] == "verified"
                assert fresh.findings["agents"][-1]["invoice_line_proof"]["invoice"]["attachment_id"] == new_attachment.id
                assert run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization,
                                 reaudit_request_id=requested.id).id == fresh.id
                assert run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization).id == snapshot.id
                with pytest.raises(GovernanceBlocked, match="must be linked"):
                    open_case(db, auditor, fresh.id)
                before_link = create_snapshot(db, reviewer, batch.id)
                assert before_link.dataset["rows"][0]["payable"] is None
                link = append_event(db, auditor, case.id, "link_reaudit", {"new_snapshot_id": fresh.id})
                linked_case = db.get(GovernanceCase, link.payload["linked_case_id"])
                assert run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization,
                                 reaudit_request_id=requested.id).id == fresh.id
                append_event(db, auditor, linked_case.id, "propose", {})
                with pytest.raises(GovernanceBlocked, match="permission denied|self approval"):
                    append_event(db, auditor, linked_case.id, "approve", {})
                append_event(db, reviewer, linked_case.id, "approve", {})
                final = create_snapshot(db, reviewer, batch.id)
                assert len(db.scalars(select(AuditSnapshot)).all()) == 2
                assert baseline.dataset["rows"][0]["payable"] is None
                assert final.summary["by_currency"]["YER"]["approved_count"] == 1
                assert final.summary["by_currency"]["YER"]["payable"] == "64.00"
                assert final.summary["by_currency"]["YER"]["deductions"] == "136.00"
                return
            if scenario in ("invoice_gross", "invoice_net"):
                response = _request(db, auditor, "GET", f"/api/v1/audits/{snapshot.id}")
                assert response.status_code == 200
                assert response.json()["findings"] == snapshot.findings
                assert "signed_policy_replay" not in response.json()["verification"]
                assert key.hex() not in response.text
            evidence = {finding["agent"]: finding for finding in snapshot.findings["agents"]}
            if not invoice_case or scenario in ("invoice_gross", "invoice_net"):
                assert attachment.id in evidence["evidence"]["reference"]
            assert snapshot.calculation["source_id"] == entry.extracted_record_id
            case = open_case(db, auditor, snapshot.id)
            proposed = append_event(db, auditor, case.id, "propose", {"reason_code": "SYN_PILOT"})
            if is_reaudit or scenario in ("standard", "invoice_gross", "invoice_mapped_gross"):
                assert snapshot.verification["status"] == "verified"
                assert snapshot.calculation["claimed"] == ("200.00" if invoice_case else "200.13")
                assert snapshot.calculation["payable"] == "64.00"
                assert snapshot.calculation["contract_id"] == contract.id
                approved = append_event(db, reviewer, case.id, "approve", {})
                assert approved.kind == "approve"
                if invoice_case:
                    finding = evidence["evidence"]
                    proof = finding["invoice_line_proof"]
                    assert proof["invoice"]["document_sha256"] == sha256(invoice_file).hexdigest()
                    assert proof["invoice"]["locator"]["row"] == 2
                    assert proof["claim_document_sha256"] == sha256(source).hexdigest()
                    assert proof["claim_record_id"] == entry.extracted_record_id
                    if mapped:
                        assert entry.source_values["المبلغ"] == "200.0000"
                        assert "claimed_amount" not in entry.source_values
                        assert proof["schema"] == 2
                        assert proof["claim_mapping_sha256"] == db.get(ClaimXlsxMapping, batch.id).sha256
                        invalid_mapping = deepcopy(snapshot.findings["agents"])
                        invalid_mapping[-1]["invoice_line_proof"]["claim_mapping_sha256"] = "a" * 64
                        assert not verify_marked_gross_proof(entry, invalid_mapping)
                    else:
                        assert proof["schema"] == 1
                    assert "SYN-M" not in json.dumps(proof)
                    changed = deepcopy(snapshot.findings["agents"])
                    assert verify_marked_gross_proof(entry, changed)
                    changed[-1]["invoice_line_proof"]["invoice"]["locator"]["row"] = 3
                    assert not verify_marked_gross_proof(entry, changed)
                    assert "invoice_amount_basis_unverified" in verify(
                        entry, changed, snapshot.calculation, policy=POLICY)["issues"]
                    report, _ = freeze_batch(batch, [entry], [snapshot], [case], [proposed, approved])
                    assert report["rows"][0]["state"] == "approved"
                    assert report["rows"][0]["payable"] == "64.00"
                    if is_reaudit:
                        first = create_snapshot(db, reviewer, batch.id)
                        append_event(db, auditor, case.id, "object", {},
                                     evidence_document_id=invoice["document_id"])
                        append_event(db, auditor, case.id, "request_reaudit", {})
                        # A second signed synthetic grant models the existing
                        # separate-snapshot path, not same-policy reruns.
                        next_policy = replace(POLICY, policy_id="SYN-REAUDIT")
                        new_digest = fingerprint_policy(next_policy)
                        new_signature = hmac.new(os.environ["MCIAS_G5_POLICY_VERIFICATION_KEY"].encode(),
                            "|".join((org.id, new_digest, auditor.id, reviewer.id)).encode(),
                            sha256).hexdigest()
                        enroll_grant(db, actor=auditor, **{**grant, "policy_id": next_policy.policy_id,
                            "policy_fingerprint": new_digest, "signature": new_signature})
                        new_auth = verify_registered_policy(db, organization_id=org.id,
                                                           policy_fingerprint=new_digest)
                        fresh = run_audit(db, auditor, entry.id, next_policy,
                                          verified_authorization=new_auth)
                        if scenario == "invoice_reaudit_linked":
                            link = append_event(db, auditor, case.id, "link_reaudit",
                                                {"new_snapshot_id": fresh.id})
                            assert link.snapshot_id == fresh.id
                            second = db.get(GovernanceCase, link.payload["linked_case_id"])
                        else:
                            second = open_case(db, auditor, fresh.id)
                        append_event(db, auditor, second.id, "propose", {})
                        append_event(db, reviewer, second.id, "approve", {})
                        revised = create_snapshot(db, reviewer, batch.id)
                        updated = revised.dataset["rows"][0]
                        assert updated["audit_snapshot_id"] == fresh.id
                        if scenario == "invoice_reaudit_unlinked":
                            assert updated["hold_reason"] == "unresolved_reaudit_lineage"
                            assert updated["payable"] is updated["deduction"] is None
                        else:
                            assert updated["state"] == "approved"
                            assert updated["payable"] == "64.00"
                        assert first.dataset["rows"][0]["audit_snapshot_id"] == snapshot.id
                        assert first.dataset["rows"][0]["payable"] == "64.00"
                        return
                    broken = deepcopy(snapshot)
                    broken.findings = {"agents": changed}
                    report, _ = freeze_batch(batch, [entry], [broken], [case], [proposed, approved])
                    assert report["rows"][0]["state"] == "held"
                    assert report["rows"][0]["payable"] is None
            elif invoice_case:
                assert evidence["evidence"]["reason"] == {
                    "invoice_amount_conflict": "invoice_line_identity_or_amount_mismatch",
                    "invoice_basis_conflict": "invoice_line_basis_or_provenance_mismatch",
                    "invoice_service_conflict": "independent_invoice_line_missing",
                    "invoice_missing": "independent_invoice_line_missing",
                    "invoice_net": "net_policy_not_supported",
                    "invoice_mapped_net": "net_policy_not_supported",
                    "invoice_mapped_bad_pin": "claim_source_unverified",
                    "invoice_mapped_ambiguous": "claim_source_unverified",
                    "invoice_ambiguous": "invoice_line_ambiguous",
                    "invoice_original_corrupt": "invoice_original_unverified",
                    "invoice_unknown_basis": "explicit_invoice_reference_and_amount_basis_required",
                    "invoice_missing_store": "invoice_original_verification_unavailable",
                }[scenario]
                assert snapshot.verification["status"] == "held"
                assert snapshot.calculation["payable"] is None and snapshot.calculation["deductions"] == []
                with pytest.raises(GovernanceBlocked, match="held or unverified"):
                    append_event(db, reviewer, case.id, "approve", {})
            else:
                held_by = {"duplicate": "duplicates", "no_enrollment": "eligibility",
                           "tariff_mismatch": "tariff", "overlapping_contracts": "contract"}
                assert evidence[held_by[scenario]]["status"] in {"hold", "review"}
                assert snapshot.verification["status"] == "held"
                assert snapshot.calculation["payable"] is None
                with pytest.raises(GovernanceBlocked, match="held or unverified"):
                    append_event(db, reviewer, case.id, "approve", {})
                assert append_event(db, reviewer, case.id, "hold", {}).kind == "hold"
    finally:
        engine.dispose()
        if admin is not None:
            with admin.begin() as connection:
                connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            admin.dispose()
