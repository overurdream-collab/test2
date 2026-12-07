"""Eight specialized *advisory* checks, with explicit provenance and no AI verdict."""
from sqlalchemy import select
from mcias.audit_invoice_evidence import inspect_invoice_line
from mcias.models_reference import BeneficiaryEnrollment, ProviderTariff
from mcias.models_claims import ClaimAttachment, ClaimEntry
from mcias.reference import ReferenceConflict, active_contract

AGENTS=("eligibility","contract","tariff","exclusion","caps","cost_sharing","duplicates","evidence")

def inspect_claim(db,claim:ClaimEntry,policy,*,expected_tariff=None,expected_currency=None,evidence_store=None):
    findings=[]
    def add(agent,status,reason,reference=None):
        findings.append({"agent":agent,"status":status,"reason":reason,"reference":reference})
    enrollment=db.scalars(select(BeneficiaryEnrollment).where(
        BeneficiaryEnrollment.organization_id==claim.organization_id,
        BeneficiaryEnrollment.beneficiary_token==claim.beneficiary_token,
        BeneficiaryEnrollment.effective_from<=claim.service_date,
        BeneficiaryEnrollment.effective_until>claim.service_date)).all()
    add("eligibility","pass" if len(enrollment)==1 else "hold",
        "active enrollment" if len(enrollment)==1 else "missing or ambiguous enrollment",
        enrollment[0].id if len(enrollment)==1 else None)
    try:
        contract=active_contract(db,claim.organization_id,claim.provider_code,claim.service_date)
    except ReferenceConflict:
        contract=None
        contract_reason="conflicting active contracts"
    else:
        contract_reason="approved active contract" if contract else "no approved contract"
    add("contract","pass" if contract else "hold",contract_reason,contract.id if contract else None)
    tariff=db.scalar(select(ProviderTariff).where(ProviderTariff.contract_id==contract.id,
        ProviderTariff.service_code==claim.service_code)) if contract else None
    if tariff is None:
        tariff_reason="tariff missing"
    elif tariff.currency!=claim.currency:
        tariff_reason="tariff currency mismatch"
    elif expected_currency is not None and claim.currency!=expected_currency:
        tariff_reason="claim currency differs from authorized financial policy"
    elif expected_tariff is not None and tariff.amount!=expected_tariff:
        tariff_reason="financial policy tariff differs from approved G3 tariff"
    else:
        tariff_reason=None
    tariff_ok=tariff_reason is None
    add("tariff","pass" if tariff_ok else "hold",tariff_reason or "approved matching tariff",
        tariff.id if tariff else None)
    add("exclusion","pass" if policy.approved else "hold","policy-backed exclusion" if policy.approved else "unapproved policy",policy.policy_id)
    add("caps","pass" if policy.approved else "hold","policy-backed cap" if policy.approved else "unapproved policy",policy.policy_id)
    add("cost_sharing","pass" if policy.approved else "hold","policy-backed cost sharing" if policy.approved else "unapproved policy",policy.policy_id)
    duplicates=db.scalars(select(ClaimEntry.id).where(ClaimEntry.organization_id==claim.organization_id,
        ClaimEntry.claim_reference==claim.claim_reference,ClaimEntry.id!=claim.id)).all()
    add("duplicates","review" if duplicates else "pass","possible repeated reference" if duplicates else "unique reference",
        duplicates[:10] if duplicates else None)
    attachments=db.scalars(select(ClaimAttachment.id).where(
        ClaimAttachment.organization_id==claim.organization_id,ClaimAttachment.claim_id==claim.id)).all()
    invoice = inspect_invoice_line(db,claim,evidence_store)
    evidence_complete = bool(attachments) if invoice is None else invoice["status"] == "pass"
    if invoice is None:
        add("evidence","pass" if attachments else "hold","attachment linked" if attachments else "no linked evidence",
            attachments)
    else:
        proof=invoice.get("proof")
        add("evidence",invoice["status"],invoice["reason"],
            [proof["invoice"]["attachment_id"]] if proof else [])
        if proof:
            findings[-1]["invoice_line_proof"]=proof
    assert tuple(x["agent"] for x in findings)==AGENTS
    return {"findings":findings,"contract":contract,"tariff":tariff if tariff_ok else None,
            "enrollment":enrollment[0] if len(enrollment)==1 else None,
            "eligible":len(enrollment)==1,"evidence_complete":evidence_complete,
            "review_required":bool(duplicates) or any(x["status"]=="hold" for x in findings)}
