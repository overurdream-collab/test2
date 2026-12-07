"""Stored synthetic G4 data through G5/G6/G7/G8 services, not OCR or production."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import hmac
import json
import secrets
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from mcias.audit_authorization import verify_registered_policy
from mcias.audit_policy_lifecycle import enroll_grant
from mcias.audit_service import fingerprint_policy, run_audit
from mcias.claim_batches import attach, resume, stage
from mcias.governance_g6 import append_event, open_case
from mcias.intelligence_service_g8 import create_run, verify_run
from mcias.intelligence_executive_gateway_g8 import execute as run_executive
from mcias.models import Base, Organization, SessionToken, SourceFile, User
from mcias.models_claims import ClaimEntry
from mcias.models_ingestion import ExtractedSourceRecord, IngestionDocument, IngestionJob
from mcias.models_reference import (
    BeneficiaryCategory, BeneficiaryEnrollment, ContractVersion, ProviderTariff,
)
from mcias.reporting_g7 import _precision_review, create_snapshot, verify_snapshot
from mcias.reporting_g7_explorer import entries as report_entries
from mcias.palermo2 import verify as verify_palermo
from tests.test_commercial_g5 import POLICY, _grant_permissions


@pytest.mark.parametrize("extra_precision", [False, True])
def test_approved_g5_g6_flows_into_frozen_g7_and_review_only_g8(monkeypatch, extra_precision):
    key = secrets.token_hex(32)
    monkeypatch.setenv("MCIAS_ENVIRONMENT", "development")
    monkeypatch.setenv("MCIAS_G5_POLICY_VERIFICATION_KEY", key)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine, expire_on_commit=False) as db:
            org = Organization(name="SYN handoff")
            db.add(org)
            db.flush()
            proposer = User(username="SYN-handoff-propose", password_hash="not-login",
                            organization_id=org.id)
            reviewer = User(username="SYN-handoff-review", password_hash="not-login",
                            organization_id=org.id)
            db.add_all([proposer, reviewer])
            db.flush()
            _grant_permissions(db, proposer, "claims.read", "policies.approve",
                               "governance.propose", "reports.read", "reports.details.read", "intelligence.run")
            _grant_permissions(db, reviewer, "policies.review", "governance.approve", "reports.read")
            tokens = [secrets.token_hex(24) for _ in range(2)]
            for actor, token in zip((proposer, reviewer), tokens):
                db.add(SessionToken(user_id=actor.id, token_hash=sha256(token.encode()).hexdigest(),
                                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
            dates = {"effective_from": date(2026, 1, 1), "effective_until": date(2027, 1, 1)}
            category = BeneficiaryCategory(organization_id=org.id, code="SYN", description="Synthetic")
            contract = ContractVersion(organization_id=org.id, provider_code="SYN-P",
                                       version=1, status="approved", **dates)
            db.add_all([category, contract])
            db.flush()
            db.add(BeneficiaryEnrollment(organization_id=org.id, beneficiary_token="SYN-NOT-IN-G8",
                                         category_id=category.id, **dates))
            db.add(ProviderTariff(contract_id=contract.id, service_code="SYN-S", currency="YER",
                                  amount=POLICY.tariff))
            source_sha = sha256(b"SYN phase handoff source").hexdigest()
            source = SourceFile(sha256=source_sha, original_filename="SYN-handoff.csv",
                                storage_key="SYN-phase-handoff-object")
            db.add(source)
            db.flush()
            document = IngestionDocument(organization_id=org.id, source_id=source.id, sha256=source_sha,
                                         filename="SYN-handoff.csv", status="extracted")
            db.add(document)
            db.flush()
            job = IngestionJob(organization_id=org.id, document_id=document.id, status="extracted",
                               manifest={"complete": True})
            db.add(job)
            db.flush()
            for index in range(6):
                db.add(ExtractedSourceRecord(job_id=job.id,
                    locator={"kind": "row", "index": index + 2, "row": index + 2},
                    values={"claim_reference": f"SYN-ROW-{index}", "beneficiary_token": "SYN-NOT-IN-G8",
                            "provider_code": "SYN-P", "service_code": "SYN-S", "service_date": "2026-10-10",
                            "claimed_amount": "200.1250" if extra_precision and index == 5 else "200.00",
                            "currency": "YER"}, confidence=100))
            db.commit()
            digest = fingerprint_policy(POLICY)
            signature = hmac.new(key.encode(), "|".join((org.id, digest, proposer.id, reviewer.id)).encode(),
                                 sha256).hexdigest()
            enroll_grant(db, actor=proposer, organization_id=org.id, policy_id=POLICY.policy_id,
                         policy_fingerprint=digest, approver_id=proposer.id, reviewer_id=reviewer.id,
                         signature=signature)
            authorization = verify_registered_policy(db, organization_id=org.id, policy_fingerprint=digest)
            batch = stage(db, proposer, document.id)
            assert resume(db, proposer, batch.id)["imported_count"] == 6
            entries = db.scalars(select(ClaimEntry).where(ClaimEntry.batch_id == batch.id)
                                 .order_by(ClaimEntry.claim_reference)).all()
            lineage = {}
            for index, entry in enumerate(entries):
                attach(db, proposer, entry.id, document.id)
                snapshot = run_audit(db, proposer, entry.id, POLICY, verified_authorization=authorization)
                assert snapshot.verification["status"] == "verified"
                case = open_case(db, proposer, snapshot.id)
                decision = append_event(db, proposer, case.id, "propose", {"reason_code": "SYN_PILOT"})
                if extra_precision and index == 5:
                    assert Decimal(snapshot.calculation["claimed"]) == Decimal("200.13")
                    raw = Decimal(str(entry.claimed_amount))
                    replay = verify_palermo(entry, snapshot.findings["agents"], snapshot.calculation)
                    assert _precision_review(raw, snapshot, snapshot.calculation, replay)
                    alt = SimpleNamespace(claim_id=snapshot.claim_id, policy_id=snapshot.policy_id,
                                          policy_fingerprint=snapshot.policy_fingerprint,
                                          verification=dict(snapshot.verification))
                    alt.verification.pop("precision_basis")
                    assert _precision_review(raw, alt, snapshot.calculation, replay) is None
                    alt.verification["precision_basis"] = dict(
                        snapshot.verification["precision_basis"], policy_fingerprint="0"*64)
                    assert _precision_review(raw, alt, snapshot.calculation, replay) is None
                    alt.verification["precision_basis"] = dict(
                        snapshot.verification["precision_basis"], rounding="HALF_EVEN")
                    assert _precision_review(raw, alt, snapshot.calculation, replay) is None
                    alt.verification["precision_basis"] = snapshot.verification["precision_basis"]
                    assert _precision_review(raw, alt, snapshot.calculation,
                        {"issues": replay["issues"] + ["calculation_fingerprint_mismatch"]}) is None
                if index != 5 or extra_precision:
                    decision = append_event(db, reviewer, case.id, "approve", {})
                lineage[entry.id] = (entry.extracted_record_id, snapshot.id, case.id, decision.id)

            report = create_snapshot(db, proposer, batch.id)
            assert verify_snapshot(report)
            assert report.dataset["source_sha256"] == source_sha
            totals = report.summary["by_currency"]["YER"]
            assert totals["approved_count"] == 5 and totals["held_count"] == 1
            assert Decimal(totals["payable"]) == Decimal("320.00")
            assert Decimal(totals["deductions"]) == Decimal("680.00")
            for row in report.dataset["rows"]:
                assert (row["source_record_id"], row["audit_snapshot_id"], row["governance_case_id"],
                        row["governance_event_id"]) == lineage[row["claim_id"]]
            unapproved = next(row for row in report.dataset["rows"] if row["state"] == "held")
            assert unapproved["payable"] is None and unapproved["deduction"] is None
            assert unapproved["hold_reason"] == (
                "policy_rounding_review_required" if extra_precision else "awaiting_verified_approval"
            )

            if extra_precision:
                evidence = unapproved["precision_review"]
                assert Decimal(evidence["source_claimed"]) == Decimal("200.1250")
                assert Decimal(evidence["policy_claimed"]) == Decimal("200.13")
                assert evidence["precision"] == 2 and evidence["rounding"] == "HALF_UP"
                assert Decimal(totals["approved_claimed"]) == Decimal("1000.00")
                assert Decimal(totals["held_claimed"]) == Decimal("200.1250")
                assert unapproved["audit_snapshot_id"] and evidence.keys() == {
                    "source_claimed", "policy_claimed", "precision", "rounding"
                }
                kwargs = {"state": "held", "currency": "YER", "limit": 10, "offset": 0, "db": db}
                from_authorized = report_entries(report.id, authorization="Bearer " + tokens[0], **kwargs)
                assert from_authorized["items"][0]["precision_review"] == evidence
                with pytest.raises(HTTPException) as denied:
                    report_entries(report.id, authorization="Bearer " + tokens[1], **kwargs)
                assert denied.value.status_code == 403
            else:
                assert "precision_review" not in unapproved

            analysis = create_run(db, proposer, "summary", [report.id],
                                  {"dimension": "provider", "min_group_size": 5})
            assert verify_run(analysis)
            assert analysis.result["status"] == "review_only"
            assert analysis.result["no_automatic_medical_or_financial_decision"] is True
            assert analysis.sources[0]["report_id"] == report.id
            assert analysis.sources[0]["fingerprint"] == report.fingerprint
            assert analysis.result["output"]["denominator_count"] == 6
            assert analysis.result["output"]["groups"][0]["held_count"] == 1
            assert Decimal(analysis.result["output"]["groups"][0]["payable"]) == Decimal("320.00")
            output = json.dumps(analysis.result)
            assert "SYN-NOT-IN-G8" not in output and "SYN-ROW-" not in output
            # The new read-only decision path uses the same G7 authority.
            # Neither a normal approval hold nor a signed precision hold can
            # enter the hypothetical base, and no historical record changes.
            executive = run_executive(db, proposer, "scenario", [report.id],
                {"services": ["SYN-S"], "reduction_bps": 1000})
            proof = executive["output"]["by_currency"][0]
            assert executive["sources"][0]["fingerprint"] == report.fingerprint
            assert proof["approved_claim_count"] == proof["affected_claim_count"] == 5
            assert Decimal(proof["baseline_payable"]) == Decimal("320.00")
            assert Decimal(proof["hypothetical_difference"]) == Decimal("32.00")
            assert executive["financial_writeback"] is False
            assert "SYN-NOT-IN-G8" not in json.dumps(executive)
            assert create_snapshot(db, proposer, batch.id).id == report.id
    finally:
        engine.dispose()
