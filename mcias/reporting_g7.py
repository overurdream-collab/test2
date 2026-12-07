"""G7 deterministic reports: frozen source integrity, financial reconciliation, default-deny disclosure.

This is an engineering snapshot builder, NOT institutional approval of accounting policy.
It must not change any G4, G5 or G6 record.
"""
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from hashlib import sha256
import json
from sqlalchemy import select
from mcias.audit_policy_replay import REPLAY_KEY, policy_from_witness
from mcias.models import AuditLog
from mcias.models_claims import ClaimBatch, ClaimEntry
from mcias.models_audit import AuditSnapshot
from mcias.models_governance_g6 import GovernanceCase, GovernanceEvent
from mcias.models_reporting_g7 import ReportSnapshot
from mcias.palermo2 import verify as verify_palermo2

class ReportBlocked(ValueError):
    pass

def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")

def fingerprint(dataset, summary):
    return sha256(canonical({"dataset": dataset, "summary": summary})).hexdigest()

def amount(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ReportBlocked("invalid monetary data") from exc
    if not result.is_finite() or result < 0:
        raise ReportBlocked("non-finite or negative monetary data")
    return result

def number(value):
    return format(value, "f")

def _same_org(obj, org):
    if obj.organization_id != org:
        raise ReportBlocked("cross-organization evidence mismatch")

def _precision_review(claimed, snapshot, calculation, independent, policy=None):
    """Only label an attested mismatch; never make it payable in G7."""
    verified = snapshot.verification
    if (not isinstance(verified, dict) or not isinstance(calculation, dict)
            or calculation.get("status") != "calculated"
            or verified.get("status") != "verified" or verified.get("issues") != []
            or verified.get("claim_id") != snapshot.claim_id
            or calculation.get("policy_id") != snapshot.policy_id
            or not calculation.get("fingerprint")
            or verified.get("calculation_fingerprint") != calculation["fingerprint"]
            or independent.get("issues") != ["invalid_monetary_values"]):
        return None
    basis = verified.get("precision_basis")
    if (not isinstance(basis, dict) or basis.get("schema") != 1
            or basis.get("policy_fingerprint") != snapshot.policy_fingerprint
            or type(basis.get("precision")) is not int or basis["precision"] not in (0, 2, 4)
            or not isinstance(basis.get("rounding"), str)):
        return None
    if policy is not None and (basis["precision"], basis["rounding"]) != (policy.precision, policy.rounding):
        return None
    mode = {"HALF_UP": ROUND_HALF_UP, "HALF_EVEN": ROUND_HALF_EVEN}.get(basis["rounding"])
    if mode is None:
        return None
    try:
        raw = amount(basis.get("source_claimed"))
        reconciled = amount(basis.get("policy_claimed"))
        if (raw != claimed or raw == reconciled or reconciled != amount(calculation.get("claimed"))
                or raw.quantize(Decimal(1).scaleb(-basis["precision"]), rounding=mode) != reconciled):
            return None
    except (ReportBlocked, DecimalException):
        return None
    return {"source_claimed": number(raw), "policy_claimed": number(reconciled),
            "precision": basis["precision"], "rounding": basis["rounding"]}


def _replay_signed_policy(claim, snapshot, findings, calculation, stored):
    """Recompute the exact approved policy when a G5 replay witness exists."""
    policy = policy_from_witness(stored[REPLAY_KEY], snapshot.policy_fingerprint)
    if (policy is None or policy.policy_id != snapshot.policy_id
            or stored.get("status") != "verified" or stored.get("issues") != []
            or stored.get("claim_id") != claim.id
            or not isinstance(calculation, dict)
            or not calculation.get("fingerprint")
            or stored.get("calculation_fingerprint") != calculation["fingerprint"]):
        return None
    independent = verify_palermo2(claim, findings, calculation, policy=policy)
    return policy if independent["status"] == "verified" else None


_REAUDIT_KINDS = {"object", "request_reaudit", "link_reaudit"}


def _unresolved_reaudit(claim, snapshots, selected, chosen_case, by_snapshot, by_case):
    """Require an explicit G6 path from each older objection to this case.

    Newer timestamps only select a candidate for the report. They do not
    establish that a different G5 snapshot supersedes a G6 objection.
    """
    reachable = {chosen_case.id: selected} if chosen_case is not None else {}
    bound = getattr(selected, "reaudit_request_id", None)
    verified_bound_link = bound is None
    for previous in sorted(snapshots, key=lambda s: (s.created_at, s.id), reverse=True):
        if previous.id == selected.id:
            continue
        cases = by_snapshot.get(previous.id, [])
        for case in cases:
            events = sorted(by_case.get(case.id, []), key=lambda e: (e.version, e.id))
            relevant = [e for e in events if e.kind in _REAUDIT_KINDS]
            if not relevant:
                continue
            if case.claim_id != claim.id or len(cases) != 1 or len(events) < 3:
                return True
            objection, request, link = events[-3:]
            if (objection.kind, request.kind, link.kind) != ("object", "request_reaudit", "link_reaudit"):
                return True
            payload = link.payload
            if not isinstance(payload, dict) or not isinstance(payload.get("linked_case_id"), str):
                return True
            successor = reachable.get(payload["linked_case_id"])
            if (successor is None or successor.created_at <= previous.created_at
                    or link.snapshot_id != successor.id or payload.get("new_snapshot_id") != successor.id
                    or request.snapshot_id != previous.id or objection.snapshot_id != previous.id
                    or not objection.evidence_document_id
                    or request.version != objection.version + 1 or link.version != request.version + 1):
                return True
            if getattr(successor, "reaudit_request_id", None) not in (None, request.id):
                return True
            if successor.id == selected.id and request.id == bound:
                verified_bound_link = True
            reachable[case.id] = previous
    return not verified_bound_link


def freeze_batch(batch, claims, snapshots, cases, events):
    """Pure builder; never rounds or invents an institution's accounting policy."""
    org = batch.organization_id
    by_claim, by_snapshot, by_case = {}, {}, {}
    for s in snapshots:
        _same_org(s, org)
        by_claim.setdefault(s.claim_id, []).append(s)
    for c in cases:
        _same_org(c, org)
        by_snapshot.setdefault(c.audit_snapshot_id, []).append(c)
    for e in events:
        _same_org(e, org)
        by_case.setdefault(e.case_id, []).append(e)

    rows = []
    totals = {}
    observed = set()
    for claim in sorted(claims, key=lambda item: item.id):
        _same_org(claim, org)
        if claim.batch_id != batch.id or claim.id in observed:
            raise ReportBlocked("claim batch integrity failure")
        observed.add(claim.id)
        claimed = amount(claim.claimed_amount)
        if not isinstance(claim.source_values, dict) or not isinstance(claim.source_locator, dict):
            raise ReportBlocked("original source provenance is missing")
        if len(claim.currency) != 3 or not claim.currency.isupper():
            raise ReportBlocked("invalid claim currency")
        possible = by_claim.get(claim.id, [])
        snapshot = max(possible, key=lambda s: (s.created_at, s.id)) if possible else None
        if snapshot:
            _same_org(snapshot, org)
        cands = by_snapshot.get(snapshot.id, []) if snapshot else []
        if any(case.claim_id != claim.id for case in cands):
            raise ReportBlocked("governance case claim mismatch")
        # Historical concurrent creations can leave multiple cases. No case or
        # decision takes precedence: keep the claim in the review register.
        duplicate_cases = len(cands) > 1
        chosen_case = cands[0] if len(cands) == 1 else None
        events_for_case = by_case.get(chosen_case.id, []) if chosen_case else []
        if any(e.snapshot_id != chosen_case.audit_snapshot_id for e in events_for_case):
            raise ReportBlocked("governance evidence snapshot mismatch")
        latest = max(events_for_case, key=lambda e: (e.version, e.id)) if events_for_case else None
        state = "held"
        reason = "duplicate_governance_cases" if duplicate_cases else "awaiting_verified_approval"
        payable = None
        deduction = None
        precision_review = None
        if snapshot and latest and latest.kind == "approve" and _unresolved_reaudit(
                claim, possible, snapshot, chosen_case, by_snapshot, by_case):
            reason = "unresolved_reaudit_lineage"
        elif snapshot and latest and latest.kind == "approve":
            calc = snapshot.calculation
            findings = snapshot.findings.get("agents", []) if isinstance(snapshot.findings, dict) else []
            independent = verify_palermo2(claim, findings, calc)
            stored = snapshot.verification if isinstance(snapshot.verification, dict) else {}
            replay = _replay_signed_policy(claim, snapshot, findings, calc, stored) if REPLAY_KEY in stored else None
            replay_passes = REPLAY_KEY not in stored or replay is not None
            if (isinstance(calc, dict) and calc.get("status") == "calculated"
                and independent["status"] == "verified"
                and stored.get("status") == "verified"
                and replay_passes
                and calc.get("currency") == claim.currency
                and calc.get("source_id") == claim.extracted_record_id):
                calc_claimed = amount(calc.get("claimed"))
                candidate = amount(calc.get("payable"))
                steps = calc.get("deductions")
                if not isinstance(steps, list):
                    raise ReportBlocked("missing deduction evidence")
                deductions = sum((amount(x["deduction"]) for x in steps), Decimal(0))
                actual = calc.get("fingerprint")
                recalculated = sha256(canonical({k: v for k, v in calc.items()
                                                if k != "fingerprint"})).hexdigest()
                if (calc_claimed == claimed and candidate + deductions == claimed
                    and actual == recalculated):
                    state, reason, payable, deduction = "approved", None, number(candidate), number(deductions)
                else:
                    reason = "financial_reconciliation_hold"
            else:
                precision_review = (_precision_review(claimed, snapshot, calc, independent, replay)
                                    if replay_passes else None)
                reason = ("policy_rounding_review_required" if precision_review is not None
                          else "unverified_calculation_hold")
        if latest and latest.kind == "object":
            state, reason = "held", "open_objection"
        item = {
            "claim_id": claim.id, "claim_reference": claim.claim_reference,
            "beneficiary_token": claim.beneficiary_token,
            "currency": claim.currency, "claimed": number(claimed),
            "state": state, "hold_reason": reason,
            "payable": payable, "deduction": deduction,
            "audit_snapshot_id": snapshot.id if snapshot else None,
            "governance_case_id": chosen_case.id if chosen_case else None,
            "governance_event_id": latest.id if latest else None,
            "governance_event_version": latest.version if latest else None,
            "source_record_id": claim.extracted_record_id,
            "source_locator": claim.source_locator,
            "source_values": claim.source_values,
        }
        if precision_review is not None:
            item["precision_review"] = precision_review
        rows.append(item)
        tot = totals.setdefault(claim.currency, {
            "claimed": Decimal(0), "approved_claimed": Decimal(0),
            "held_claimed": Decimal(0), "payable": Decimal(0),
            "deductions": Decimal(0), "approved_count": 0, "held_count": 0,
        })
        tot["claimed"] += claimed
        if state == "approved":
            tot["approved_claimed"] += claimed
            tot["payable"] += amount(payable)
            tot["deductions"] += amount(deduction)
            tot["approved_count"] += 1
        else:
            tot["held_claimed"] += claimed
            tot["held_count"] += 1

    if batch.imported_count != len(rows) or batch.record_count != len(rows) or batch.status != "imported":
        raise ReportBlocked("batch not fully imported; report cannot be reconciled")
    summary = {"total_claims": len(rows), "by_currency": {}}
    for currency, values in sorted(totals.items()):
        if values["approved_claimed"] + values["held_claimed"] != values["claimed"]:
            raise ReportBlocked("T20 claim aggregation failed")
        if values["payable"] + values["deductions"] != values["approved_claimed"]:
            raise ReportBlocked("T20 payable reconciliation failed")
        summary["by_currency"][currency] = {
            k: v if isinstance(v, int) else number(v) for k, v in values.items()
        }
    dataset = {"schema": 1, "organization_id": org, "batch_id": batch.id,
               "source_sha256": batch.source_sha256, "rows": rows}
    return dataset, summary

def verify_snapshot(report):
    if report.fingerprint != fingerprint(report.dataset, report.summary):
        raise ReportBlocked("frozen report integrity failure")
    return True

def create_snapshot(db, actor, batch_id):
    if not actor.active or not actor.organization_id:
        raise ReportBlocked("active organization required")
    # Lock the batch to serialize versions. PostgreSQL is authoritative.
    batch = db.scalar(select(ClaimBatch).where(
        ClaimBatch.id == batch_id, ClaimBatch.organization_id == actor.organization_id
    ).with_for_update())
    if batch is None:
        raise ReportBlocked("batch not accessible")
    claims = db.scalars(select(ClaimEntry).where(
        ClaimEntry.batch_id == batch_id, ClaimEntry.organization_id == actor.organization_id
    ).order_by(ClaimEntry.id)).all()
    if len(claims) > 10000:
        raise ReportBlocked("report exceeds the provisional 10000-claim engineering limit")
    snapshots = db.scalars(select(AuditSnapshot).join(
        ClaimEntry, AuditSnapshot.claim_id == ClaimEntry.id
    ).where(ClaimEntry.batch_id == batch_id,
            AuditSnapshot.organization_id == actor.organization_id)).all()
    cases = db.scalars(select(GovernanceCase).join(
        ClaimEntry, GovernanceCase.claim_id == ClaimEntry.id
    ).where(ClaimEntry.batch_id == batch_id,
            GovernanceCase.organization_id == actor.organization_id)).all()
    events = db.scalars(select(GovernanceEvent).join(
        GovernanceCase, GovernanceEvent.case_id == GovernanceCase.id
    ).join(ClaimEntry, GovernanceCase.claim_id == ClaimEntry.id).where(
        ClaimEntry.batch_id == batch_id,
        GovernanceEvent.organization_id == actor.organization_id)).all()
    dataset, summary = freeze_batch(batch, claims, snapshots, cases, events)
    digest = fingerprint(dataset, summary)
    previous = db.scalar(select(ReportSnapshot).where(
        ReportSnapshot.organization_id == actor.organization_id,
        ReportSnapshot.batch_id == batch_id
    ).order_by(ReportSnapshot.version.desc()).limit(1))
    if previous:
        verify_snapshot(previous)
        if previous.fingerprint == digest:
            return previous
    report = ReportSnapshot(organization_id=actor.organization_id, batch_id=batch_id,
        version=previous.version + 1 if previous else 1, dataset=dataset, summary=summary,
        fingerprint=digest, created_by=actor.id)
    db.add(report)
    db.flush()
    db.add(AuditLog(actor_id=actor.id, action="g7_report_frozen",
        resource_type="report_snapshot", resource_id=report.id,
        details={"batch_id": batch_id, "version": report.version, "sha256": digest}))
    db.commit()
    return report

def beneficiary_statement(report, token):
    verify_snapshot(report)
    if not token:
        raise ReportBlocked("beneficiary token is required")
    rows = report.dataset["rows"]
    return {"report_id": report.id, "report_version": report.version,
            "beneficiary_token": token, "items": [
                {"claim_reference": row["claim_reference"], "currency": row["currency"],
                 "claimed": row["claimed"], "payable": row["payable"],
                 "state": row["state"], "hold_reason": row["hold_reason"]}
                for row in rows if row["beneficiary_token"] == token
            ]}
