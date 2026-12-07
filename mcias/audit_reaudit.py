"""Narrow internal re-audit of GROSS claims held for missing independent evidence."""

from sqlalchemy import select

from mcias.audit_engine import PolicyBlocked
from mcias.audit_invoice_evidence import verify_marked_gross_proof
from mcias.models_audit import AuditSnapshot
from mcias.models_governance_g6 import GovernanceCase, GovernanceEvent
from mcias.policy import has_permission


def _event(case, event, snapshot_id, kind):
    return (event is not None and event.kind == kind and event.case_id == case.id
            and event.organization_id == case.organization_id and event.snapshot_id == snapshot_id)


def resolve_reaudit(db, actor, claim, policy_fingerprint, request_id):
    if (not isinstance(request_id, str) or not request_id or len(request_id) > 36
            or not has_permission(db, actor, "claims.read")
            or not has_permission(db, actor, "governance.reaudit")):
        raise PolicyBlocked("re-audit request is not accessible")
    request = db.get(GovernanceEvent, request_id)
    if request is None or request.organization_id != actor.organization_id:
        raise PolicyBlocked("re-audit request is not accessible")
    if (db.get_bind().dialect.name == "postgresql"
            and db.connection().get_isolation_level() != "READ COMMITTED"):
        raise PolicyBlocked("re-audit requires PostgreSQL READ COMMITTED")
    # G6 append_event also locks this case row, so it cannot link or change
    # the request halfway through re-audit, and concurrent retries serialize.
    case = db.scalar(select(GovernanceCase).where(
        GovernanceCase.id == request.case_id,
        GovernanceCase.organization_id == actor.organization_id,
        GovernanceCase.claim_id == claim.id,
    ).with_for_update())
    if case is None or not _event(case, request, case.audit_snapshot_id, "request_reaudit"):
        raise PolicyBlocked("re-audit request is not accessible")
    parent = db.get(AuditSnapshot, case.audit_snapshot_id)
    if (parent is None or parent.claim_id != claim.id
            or parent.organization_id != actor.organization_id
            or parent.policy_fingerprint != policy_fingerprint
            or parent.calculation.get("status") != "held"
            or not any(isinstance(f, dict) and f.get("agent") == "evidence"
                       and f.get("status") == "hold"
                       and f.get("reason") == "independent_invoice_line_missing"
                       for f in parent.findings.get("agents", []))):
        raise PolicyBlocked("same-policy re-audit requires a hold for missing independent invoice evidence")
    objection = db.scalar(select(GovernanceEvent).where(
        GovernanceEvent.case_id == case.id, GovernanceEvent.version == request.version - 1,
    ))
    if not _event(case, objection, parent.id, "object") or not objection.evidence_document_id:
        raise PolicyBlocked("re-audit requires a preceding objection with evidence")
    latest = db.scalar(select(GovernanceEvent).where(GovernanceEvent.case_id == case.id)
                       .order_by(GovernanceEvent.version.desc()).limit(1))
    existing = db.scalar(select(AuditSnapshot).where(AuditSnapshot.reaudit_request_id == request.id))
    if existing and (existing.claim_id != claim.id or existing.organization_id != actor.organization_id
                     or existing.policy_fingerprint != policy_fingerprint):
        raise PolicyBlocked("re-audit snapshot scope mismatch")
    if latest is None or (latest.id != request.id and not (
            existing is not None and _event(case, latest, existing.id, "link_reaudit")
            and latest.version == request.version + 1
            and isinstance(latest.payload, dict) and latest.payload.get("new_snapshot_id") == existing.id)):
        raise PolicyBlocked("re-audit request is no longer current")
    return objection, existing


def require_new_invoice(claim, findings, objection):
    if not verify_marked_gross_proof(claim, findings):
        raise PolicyBlocked("re-audit requires a verified independent GROSS invoice")
    evidence = [f for f in findings if f["agent"] == "evidence"]
    if len(evidence) != 1:
        raise PolicyBlocked("re-audit requires a verified independent GROSS invoice")
    invoice = evidence[0].get("invoice_line_proof", {}).get("invoice", {})
    if invoice.get("document_id") != objection.evidence_document_id:
        raise PolicyBlocked("re-audit invoice must match the objection evidence")
