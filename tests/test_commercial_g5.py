"""Synthetic G4 -> G5 -> G6 pilot; no institution policy or production activation."""

from datetime import date
from decimal import Decimal
from hashlib import sha256
import hmac
import json
import secrets

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from mcias.audit_agents import AGENTS
from mcias.audit_authorization import verify_registered_policy
from mcias.audit_engine import AuditPolicy, evaluate
from mcias.audit_policy_lifecycle import enroll_grant
from mcias.audit_service import fingerprint_policy, run_audit
from mcias.claim_batches import attach, resume, stage
from mcias.governance_g6 import GovernanceBlocked, append_event, open_case
from mcias.ingestion.orchestrator import ingest
from mcias.models import Base, Organization, Permission, Role, RolePermission, User, UserRole
from mcias.models_claims import ClaimEntry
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


@pytest.mark.parametrize("scenario", ["standard", "duplicate", "no_enrollment", "tariff_mismatch",
                                        "overlapping_contracts"])
def test_synthetic_document_audit_human_review(tmp_path, monkeypatch, scenario):
    monkeypatch.setenv("MCIAS_ENVIRONMENT", "development")
    monkeypatch.setenv("MCIAS_MALWARE_SCAN", "disabled")
    key = secrets.token_hex(32)
    monkeypatch.setenv("MCIAS_G5_POLICY_VERIFICATION_KEY", key)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine, expire_on_commit=False) as db:
            org = Organization(name="SYN institution")
            db.add(org)
            db.flush()
            auditor = User(username="SYN-auditor", password_hash="not-a-login", organization_id=org.id)
            reviewer = User(username="SYN-reviewer", password_hash="not-a-login", organization_id=org.id)
            db.add_all([auditor, reviewer])
            db.flush()
            _grant_permissions(db, auditor, "claims.read", "policies.approve", "governance.propose")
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
            enroll_grant(db, actor=auditor, organization_id=org.id, policy_id=POLICY.policy_id,
                         policy_fingerprint=digest, approver_id=auditor.id, reviewer_id=reviewer.id,
                         signature=signature)
            authorization = verify_registered_policy(db, organization_id=org.id, policy_fingerprint=digest)
            store = EncryptedStore(str(tmp_path / "store"), secrets.token_bytes(32))
            source = (b"claim_reference,beneficiary_token,provider_code,service_code,service_date,"
                      b"claimed_amount,currency\nSYN-C,SYN-M,SYN-P,SYN-S,2026-10-10,200.1250,YER\n")
            if scenario == "duplicate":
                source += b"SYN-C,SYN-M,SYN-P,SYN-S,2026-10-10,100.0000,YER\n"
            imported = ingest(db, store, org.id, auditor.id, "synthetic.csv", source)
            assert imported["status"] == "extracted"
            assert imported["sha256"] == sha256(source).hexdigest()
            batch = stage(db, auditor, imported["document_id"])
            assert resume(db, auditor, batch.id)["status"] == "imported"
            entry = db.scalar(select(ClaimEntry).where(ClaimEntry.batch_id == batch.id)
                              .order_by(ClaimEntry.claimed_amount.desc()))
            assert entry.source_locator["row"] == 2
            assert entry.claimed_amount == D("200.1250")
            attachment = attach(db, auditor, entry.id, imported["document_id"])
            snapshot = run_audit(db, auditor, entry.id, POLICY, verified_authorization=authorization)
            evidence = {finding["agent"]: finding for finding in snapshot.findings["agents"]}
            assert attachment.id in evidence["evidence"]["reference"]
            assert snapshot.calculation["source_id"] == entry.extracted_record_id
            case = open_case(db, auditor, snapshot.id)
            append_event(db, auditor, case.id, "propose", {"reason_code": "SYN_PILOT"})
            if scenario == "standard":
                assert snapshot.verification["status"] == "verified"
                assert snapshot.calculation["claimed"] == "200.13"
                assert snapshot.calculation["payable"] == "64.00"
                assert snapshot.calculation["contract_id"] == contract.id
                assert append_event(db, reviewer, case.id, "approve", {}).kind == "approve"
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
