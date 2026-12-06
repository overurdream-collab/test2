"""Policy-bound replay fixtures: never promote rounded source amounts into payables."""

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from mcias.audit_agents import AGENTS
from mcias.audit_engine import AuditPolicy, evaluate
from mcias.audit_service import fingerprint_policy
from mcias.reporting_g7 import freeze_batch
from test_g5_agent_order import agent_database


def _fixture(raw="200.1250", *, rounding="HALF_UP"):
    policy = AuditPolicy("SYN-PILOT-II", "YER", rounding, 2,
                         ("exclusion", "tariff", "cap", "copay"),
                         Decimal("20"), Decimal("80"), Decimal("10"),
                         Decimal("100"), approved=True)
    fp = fingerprint_policy(policy)
    amount = Decimal(raw)
    calc = evaluate(amount, "YER", policy, eligible=True, evidence_complete=True,
                    source_id="SYN-SOURCE", contract_id="SYN-CONTRACT",
                    beneficiary_enrollment_id="SYN-MEMBER")
    batch = SimpleNamespace(id="SYN-BATCH", organization_id="SYN-ORG", status="imported",
                            record_count=1, imported_count=1, source_sha256="a"*64)
    claim = SimpleNamespace(id="SYN-CLAIM", batch_id=batch.id, organization_id=batch.organization_id,
                            claimed_amount=amount, currency="YER", claim_reference="SYN-CASE",
                            extracted_record_id="SYN-SOURCE", beneficiary_token="SYN-TOKEN",
                            source_values={"claimed_amount": raw}, source_locator={"row": 2})
    findings = [{"agent": name, "status": "pass", "reference": {
        "contract": "SYN-CONTRACT", "eligibility": "SYN-MEMBER",
    }.get(name)} for name in AGENTS]
    snapshot = SimpleNamespace(
        id="SYN-SNAPSHOT", organization_id=batch.organization_id, claim_id=claim.id,
        created_at=datetime.now(timezone.utc), policy_id=policy.policy_id, policy_fingerprint=fp,
        calculation=calc, findings={"agents": findings}, verification={
            "status": "verified", "issues": [], "claim_id": claim.id,
            "calculation_fingerprint": calc["fingerprint"],
            "signed_policy_replay": {"schema": 1, "policy": {
                "policy_id": policy.policy_id, "currency": policy.currency, "rounding": policy.rounding,
                "precision": policy.precision, "order": list(policy.order),
                "copay_percent": "20", "cap": "80", "exclusion": "10", "tariff": "100", "approved": True,
            }},
        })
    if Decimal(calc["claimed"]) != amount:
        snapshot.verification["precision_basis"] = {
            "schema": 1, "policy_fingerprint": fp, "source_claimed": raw,
            "policy_claimed": calc["claimed"], "precision": 2, "rounding": rounding,
        }
    case = SimpleNamespace(id="SYN-G6", organization_id=batch.organization_id, claim_id=claim.id,
                           audit_snapshot_id=snapshot.id, created_at=snapshot.created_at)
    decision = SimpleNamespace(id="SYN-DECISION", organization_id=batch.organization_id,
                               case_id=case.id, snapshot_id=snapshot.id, version=2, kind="approve")
    return batch, claim, snapshot, case, decision


def _report(fixture):
    batch, claim, snapshot, case, decision = fixture
    data, summary = freeze_batch(batch, [claim], [snapshot], [case], [decision])
    return data["rows"][0], summary["by_currency"]["YER"]


def _assert_held(row, totals):
    assert row["state"] == "held"
    assert row["payable"] is None and row["deduction"] is None
    assert Decimal(totals["payable"]) == 0 and Decimal(totals["deductions"]) == 0
    assert Decimal(totals["held_claimed"]) == Decimal(row["claimed"])


@pytest.mark.parametrize("rounding,policy_amount", [("HALF_UP", "200.13"), ("HALF_EVEN", "200.12")])
def test_attested_rounding_stays_held_and_source_totals_are_unchanged(rounding, policy_amount):
    row, totals = _report(_fixture(rounding=rounding))
    _assert_held(row, totals)
    assert row["hold_reason"] == "policy_rounding_review_required"
    assert row["precision_review"]["source_claimed"] == "200.1250"
    assert row["precision_review"]["policy_claimed"] == policy_amount
    assert totals["claimed"] == "200.1250"


def test_new_signed_witness_does_not_change_existing_verified_total():
    row, totals = _report(_fixture("200.00"))
    assert row["state"] == "approved"
    assert totals["payable"] == "64.00" and totals["deductions"] == "136.00"


@pytest.mark.parametrize("case", ["wrong_rate", "other_fingerprint", "wrong_contract",
                                  "wrong_precision_note", "malformed_witness"])
def test_policy_or_evidence_disagreement_cannot_receive_precision_label(case):
    fixture = _fixture()
    snapshot = fixture[2]
    if case == "wrong_rate":
        snapshot.verification["signed_policy_replay"]["policy"]["copay_percent"] = "25"
    elif case == "other_fingerprint":
        snapshot.policy_fingerprint = "0"*64
        snapshot.verification["precision_basis"]["policy_fingerprint"] = "0"*64
    elif case == "wrong_contract":
        snapshot.findings["agents"][AGENTS.index("contract")]["reference"] = "SYN-OTHER"
    elif case == "wrong_precision_note":
        # Both modes produce 200.13 from this source value, so equality alone
        # does not prove the displayed rounding mode was the approved one.
        fixture = _fixture("200.1260")
        snapshot = fixture[2]
        snapshot.verification["precision_basis"]["rounding"] = "HALF_EVEN"
    else:
        snapshot.verification["signed_policy_replay"] = {"schema": True, "policy": None}
    row, totals = _report(fixture)
    _assert_held(row, totals)
    assert row["hold_reason"] == "unverified_calculation_hold"
    assert "precision_review" not in row


def test_replayed_policy_rejects_aggregate_balanced_wrong_cost_share():
    fixture = _fixture("200.00")
    snapshot = fixture[2]
    calculation = snapshot.calculation
    calculation["deductions"][-1].update(deduction="20.00", remaining="60.00")
    calculation.update(payable="60.00", total_deduction="140.00")
    body = {key: value for key, value in calculation.items() if key != "fingerprint"}
    calculation["fingerprint"] = sha256(json.dumps(body, sort_keys=True,
                                                    separators=(",", ":")).encode()).hexdigest()
    snapshot.verification["calculation_fingerprint"] = calculation["fingerprint"]
    row, totals = _report(fixture)
    _assert_held(row, totals)
    assert row["hold_reason"] == "unverified_calculation_hold"


def test_uat_25_engineering_documents_g5_api_is_still_read_only():
    from mcias.audit_api import router
    assert router.routes
    assert all(route.methods == {"GET"} for route in router.routes)


def test_new_policy_witness_is_not_disclosed_by_read_only_audit_api(monkeypatch):
    from mcias import audit_api

    _, claim, snapshot, _, _ = _fixture()
    actor = SimpleNamespace(id="SYN-READER", organization_id=claim.organization_id)
    monkeypatch.setattr(audit_api, "resolve_user", lambda *_: (actor, None))
    monkeypatch.setattr(audit_api, "require_organization", lambda *_: None)
    response = audit_api.get_snapshot(snapshot.id,
                                     db=SimpleNamespace(get=lambda *_: snapshot))
    assert "signed_policy_replay" not in response["verification"]
    assert response["verification"]["precision_basis"] == snapshot.verification["precision_basis"]
    assert snapshot.verification["signed_policy_replay"]["policy"]["tariff"] == "100"


def test_signed_policy_currency_conflict_has_no_calculated_payment(monkeypatch, agent_database):
    from dataclasses import replace
    from datetime import date
    import hmac
    import secrets

    from mcias.audit_authorization import verify_registered_policy
    from mcias.audit_policy_lifecycle import enroll_grant
    from mcias.audit_service import run_audit
    from mcias.claim_batches import attach
    from mcias.models import User
    from mcias.models_reference import (BeneficiaryCategory, BeneficiaryEnrollment,
                                        ContractVersion, ProviderTariff)
    from test_commercial_g5 import POLICY, _grant_permissions

    db, actor, document, _, claim = agent_database
    org_id = actor.organization_id
    reviewer = User(organization_id=org_id, username="SYN-currency-reviewer", password_hash="test-only")
    dates = {"effective_from": date(2026, 1, 1), "effective_until": date(2027, 1, 1)}
    contract = ContractVersion(organization_id=org_id, provider_code=claim.provider_code,
                               version=1, status="approved", **dates)
    category = BeneficiaryCategory(organization_id=org_id, code="SYN-CURRENCY", description="Synthetic")
    db.add_all([reviewer, contract, category])
    db.flush()
    db.add_all([
        BeneficiaryEnrollment(organization_id=org_id, category_id=category.id,
                              beneficiary_token=claim.beneficiary_token, **dates),
        ProviderTariff(contract_id=contract.id, service_code=claim.service_code,
                       amount=POLICY.tariff, currency=claim.currency),
    ])
    _grant_permissions(db, actor, "policies.approve")
    _grant_permissions(db, reviewer, "policies.review")
    attach(db, actor, claim.id, document.id)

    policy = replace(POLICY, currency="USD")
    key = secrets.token_hex(32)
    monkeypatch.setenv("MCIAS_G5_POLICY_VERIFICATION_KEY", key)
    digest = fingerprint_policy(policy)
    signature = hmac.new(key.encode(), "|".join((org_id, digest, actor.id, reviewer.id)).encode(),
                         sha256).hexdigest()
    enroll_grant(db, actor=actor, organization_id=org_id, policy_id=policy.policy_id,
                 policy_fingerprint=digest, approver_id=actor.id, reviewer_id=reviewer.id,
                 signature=signature)
    authorization = verify_registered_policy(db, organization_id=org_id, policy_fingerprint=digest)
    snapshot = run_audit(db, actor, claim.id, policy, verified_authorization=authorization)
    findings = {finding["agent"]: finding for finding in snapshot.findings["agents"]}
    assert findings["tariff"]["status"] == "hold"
    assert findings["tariff"]["reason"] == "claim currency differs from authorized financial policy"
    assert all(finding["status"] == "pass" for agent, finding in findings.items() if agent != "tariff")
    assert snapshot.calculation["status"] == "held"
    assert snapshot.calculation["payable"] is None and snapshot.calculation["deductions"] == []
    assert snapshot.verification["status"] == "held"
    assert "signed_policy_replay" not in snapshot.verification


def test_pending_human_decision_never_authorizes_payable_with_a_good_replay():
    batch, claim, snapshot, case, _ = _fixture("200.00")
    dataset, summary = freeze_batch(batch, [claim], [snapshot], [case], [])
    row, totals = dataset["rows"][0], summary["by_currency"]["YER"]
    _assert_held(row, totals)
    assert row["hold_reason"] == "awaiting_verified_approval"
