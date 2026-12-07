"""G5 orchestration; policy is supplied by authorized configuration, never inferred."""
from decimal import Decimal
from sqlalchemy import select
from mcias.audit_engine import AuditPolicy,PolicyBlocked,evaluate
from mcias.audit_authorization import VerifiedPolicyAuthorization, verify_registered_policy
from mcias.audit_policy_registry import resolve_grant
from mcias.audit_policy_replay import REPLAY_KEY, fingerprint_policy, make_policy_witness
from mcias.audit_agents import inspect_claim
from mcias.audit_reaudit import resolve_reaudit, require_new_invoice
from mcias.audit_invoice_evidence import verify_marked_gross_proof
from mcias.palermo2 import verify
from mcias.models_claims import ClaimEntry
from mcias.models_audit import AuditSnapshot
from mcias.models import AuditLog

def run_audit(db,actor,claim_id,policy:AuditPolicy,*,verified_authorization=None,evidence_store=None,reaudit_request_id=None):
    # The caller must supply a verified, tenant-bound authorization from a
    # trusted G1 signer; a client-side 'approved=True' flag is insufficient.
    # A caller-supplied dictionary is not proof of a cryptographic signature.
    # Only a server-verified authorization object from the trusted verifier
    # may authorize a financial snapshot.
    if type(verified_authorization) is not VerifiedPolicyAuthorization:
        raise PolicyBlocked('verified institutional policy authorization required (trusted server-side verification)')
    if (verified_authorization.organization_id!=getattr(actor,'organization_id',None)
        or verified_authorization.policy_fingerprint!=fingerprint_policy(policy)
        or not verified_authorization.signature_verified
        or not verified_authorization.independent_reviewer_verified):
        raise PolicyBlocked('policy authorization is invalid or not independently reviewed')
    if not actor.active or not actor.organization_id:
        raise PolicyBlocked("authorized active organization required")
    try:
        registered=verify_registered_policy(db,organization_id=actor.organization_id,
            policy_fingerprint=fingerprint_policy(policy))
    except ValueError as exc:
        raise PolicyBlocked(str(exc)) from exc
    if registered != verified_authorization:
        raise PolicyBlocked('authorization must match active institutional registry')
    # Re-check durable institutional authorization on every execution,
    # including after a policy grant has been revoked.
    registered_grant=resolve_grant(db,organization_id=actor.organization_id,
        policy_fingerprint=fingerprint_policy(policy),policy_id=policy.policy_id)
    if registered_grant != verified_authorization:
        raise PolicyBlocked('institutional policy grant mismatch')
    claim=db.scalar(select(ClaimEntry).where(ClaimEntry.id==claim_id,
        ClaimEntry.organization_id==actor.organization_id))
    if claim is None:
        raise PolicyBlocked("claim not accessible")
    fp=fingerprint_policy(policy)
    if reaudit_request_id is None:
        existing=db.scalar(select(AuditSnapshot).where(AuditSnapshot.claim_id==claim.id,
            AuditSnapshot.policy_fingerprint==fp, AuditSnapshot.reaudit_request_id.is_(None)))
        objection = None
    else:
        objection, existing = resolve_reaudit(db, actor, claim, fp, reaudit_request_id)
    if existing:
        if (existing.calculation.get("status") == "calculated"
                and not verify_marked_gross_proof(claim, existing.findings.get("agents"))):
            raise PolicyBlocked("existing snapshot has no verified gross invoice basis")
        return existing
    checks=inspect_claim(db,claim,policy,expected_tariff=policy.tariff,
        expected_currency=policy.currency,evidence_store=evidence_store)
    if objection is not None:
        require_new_invoice(claim, checks["findings"], objection)
    blocked=checks["review_required"] or checks["tariff"] is None or checks["contract"] is None
    if blocked:
        calculation={"status":"held","reason":"unresolved_reference_or_evidence",
            "claimed":str(claim.claimed_amount),"payable":None,"deductions":[],
            "policy_id":policy.policy_id,"source_id":claim.extracted_record_id}
    else:
        calculation=evaluate(claim.claimed_amount,claim.currency,policy,
            eligible=checks["eligible"],evidence_complete=checks["evidence_complete"],
            source_id=claim.extracted_record_id,contract_id=checks["contract"].id,
            beneficiary_enrollment_id=checks["enrollment"].id)
    verification=verify(claim,checks["findings"],calculation,policy=policy)
    if verification["status"] == "verified":
        verification[REPLAY_KEY] = make_policy_witness(policy)
        raw = Decimal(str(claim.claimed_amount))
        used = Decimal(calculation["claimed"])
        if raw != used:
            # Record the applied basis only after verification against the signed policy.
            # This is evidence for reviewers, never an authorization to settle.
            verification["precision_basis"] = {
                "schema": 1, "policy_fingerprint": fp,
                "source_claimed": format(raw, "f"), "policy_claimed": format(used, "f"),
                "precision": policy.precision, "rounding": policy.rounding,
            }
    snapshot=AuditSnapshot(organization_id=claim.organization_id,claim_id=claim.id,
        policy_id=policy.policy_id,policy_fingerprint=fp,calculation=calculation,
        findings={"agents":checks["findings"]},verification=verification,created_by=actor.id,
        reaudit_request_id=reaudit_request_id)
    db.add(snapshot);db.flush()
    db.add(AuditLog(actor_id=actor.id,action="audit_snapshot_created",
        resource_type="audit_snapshot",resource_id=snapshot.id,
        details={"claim_id":claim.id,"policy_fingerprint":fp,
                 "verification_status":verification["status"],
                 **({"reaudit_request_id":reaudit_request_id} if objection is not None else {})}))
    db.commit()
    return snapshot
