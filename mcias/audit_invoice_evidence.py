"""Explicit structured invoice-line provenance for G5 (no new financial rules).

Unmarked legacy extracts retain their existing attachment workflow. Marked rows
have to establish a unique independent extracted line, not just a file link.
A source NET declaration can be evidenced here, but is never fed into the
currently authorized gross evaluator.
"""
from hashlib import sha256
import json
import os
import re

from cryptography.exceptions import InvalidTag
from sqlalchemy import select

from mcias.claim_normalization import FIELDS, ClaimValidationError, normalize
from mcias.claim_xlsx_mapping import InvalidMapping, digest_mapping, normalize_source
from mcias.models import SourceFile
from mcias.storage import EncryptedStore
from mcias.models_claims import ClaimAttachment, ClaimBatch, ClaimXlsxMapping
from mcias.models_ingestion import (
    ExtractedSourceRecord, IngestionDocument, IngestionJob, QuarantineItem,
)

MAX_LINKS = 20
MAX_ROWS = 10_000
MARKERS = frozenset({"invoice_reference", "amount_basis"})


def _markers(values):
    return isinstance(values, dict) and not MARKERS.isdisjoint(values)


def _reference(values):
    value = values.get("invoice_reference")
    if isinstance(value, str) and 0 < len(value) <= 120 and value == value.strip():
        if all(ord(c) >= 32 and c != "\x7f" for c in value):
            return value
    return None


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


def _proof_fingerprint(proof):
    return sha256(json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _closed_document(db, org, document_id, digest, store):
    doc = db.get(IngestionDocument, document_id)
    if (doc is None or doc.organization_id != org or doc.status != "extracted"
            or doc.sha256 != digest or not _digest(digest)):
        return None
    source = db.get(SourceFile, doc.source_id)
    if source is None or source.sha256 != digest:
        return None
    try:
        store.get(source.storage_key, source.sha256)
    except (ValueError, OSError, InvalidTag):
        return None
    return doc


def _closed_job(db, org, doc):
    jobs = db.scalars(select(IngestionJob).where(
        IngestionJob.document_id == doc.id, IngestionJob.organization_id == org,
    ).limit(2)).all()
    if len(jobs) != 1:
        return None
    job = jobs[0]
    if (job.status != "extracted" or not isinstance(job.manifest, dict)
            or job.manifest.get("complete") is not True
            or job.manifest.get("format") not in ("csv", "xlsx")
            or job.manifest.get("quarantined_units") != 0
            or db.scalar(select(QuarantineItem.id).where(QuarantineItem.job_id == job.id).limit(1))):
        return None
    return job


def _valid_locator(locator):
    return (isinstance(locator, dict)
            and locator.get("kind") in ("row", "sheet")
            and type(locator.get("index")) is int and locator["index"] > 0
            and type(locator.get("row")) is int and locator["row"] >= 2)


def _attested(record):
    return record.confidence == 100 and _valid_locator(record.locator)


def _hold(reason, **proof):
    return {"status": "hold", "reason": reason, **proof}


def _normalized_claim_source(db, batch, job, record):
    mapping = db.get(ClaimXlsxMapping, batch.id)
    if mapping is None:
        return normalize_source(record, None), None
    if (mapping.job_id != job.id or job.manifest["format"] != "xlsx"
            or not isinstance(mapping.columns, dict)
            or mapping.sha256 != digest_mapping(batch.organization_id, batch.ingestion_document_id,
                                                batch.source_sha256, job.id, mapping.columns)):
        raise InvalidMapping("pinned claim source mapping is unverified")
    sheet = mapping.columns.get(str(record.locator["index"]))
    if (not isinstance(sheet, dict) or set(sheet) != set(FIELDS)
            or not all(isinstance(header, str) and header in record.values for header in sheet.values())
            or len(set(sheet.values())) != len(FIELDS)
            or not MARKERS.isdisjoint(sheet.values())
            or any(key in record.values and key != header for key, header in sheet.items())):
        # A marker cannot double as a financial field, and the mapped source
        # must not omit a competing canonical column for the same field.
        raise InvalidMapping("ambiguous marked claim source columns")
    return normalize_source(record, mapping), mapping.sha256


def inspect_invoice_line(db, claim, store):
    """Return evidence metadata, or None for an unmarked legacy claim.

    Only independently linked structured originals are supported here.
    Free text/OCR still requires review, as does conflicting or absent evidence.
    Do not export beneficiary/provider strings or source values in this proof.
    """
    raw = claim.source_values
    source_record = db.get(ExtractedSourceRecord, claim.extracted_record_id)
    if not (_markers(raw) or (source_record is not None and _markers(source_record.values))):
        return None
    if store is None:
        # Same local, server-only environment used by the G2 upload path.
        # Clients cannot choose the store or supply encryption material.
        try:
            store = EncryptedStore(os.environ["MCIAS_STORAGE_DIR"], bytes.fromhex(os.environ["MCIAS_STORAGE_KEY"]))
        except (KeyError, ValueError, OSError):
            return _hold("invoice_original_verification_unavailable")
    org = claim.organization_id
    batch = db.get(ClaimBatch, claim.batch_id)
    if batch is None or batch.organization_id != org or source_record is None:
        return _hold("claim_source_unverified")
    source_doc = _closed_document(db, org, batch.ingestion_document_id, batch.source_sha256, store)
    job = _closed_job(db, org, source_doc) if source_doc else None
    if (job is None or source_record.job_id != job.id or not _attested(source_record)
            or raw != source_record.values or claim.source_locator != source_record.locator):
        return _hold("claim_source_unverified")
    basis = raw.get("amount_basis")
    reference = _reference(raw)
    if basis not in ("GROSS", "NET") or reference is None:
        return _hold("explicit_invoice_reference_and_amount_basis_required")
    try:
        normalized, mapping_sha = _normalized_claim_source(db, batch, job, source_record)
    except (ClaimValidationError, InvalidMapping):
        return _hold("claim_source_unverified")
    if any(getattr(claim, field) != value for field, value in normalized.items()):
        return _hold("claim_source_unverified")

    links = db.scalars(select(ClaimAttachment).where(
        ClaimAttachment.organization_id == org, ClaimAttachment.claim_id == claim.id,
    ).limit(MAX_LINKS + 1)).all()
    if len(links) > MAX_LINKS:
        return _hold("invoice_evidence_scope_limit")
    match, remaining = None, MAX_ROWS
    for link in links:
        # The claim's own original is not an independent invoice.
        if link.ingestion_document_id == source_doc.id:
            continue
        invoice = _closed_document(db, org, link.ingestion_document_id, link.document_sha256, store)
        if invoice is None:
            return _hold("invoice_original_unverified")
        invoice_job = _closed_job(db, org, invoice)
        if invoice_job is None:
            return _hold("invoice_extraction_requires_review")
        records = db.scalars(select(ExtractedSourceRecord).where(
            ExtractedSourceRecord.job_id == invoice_job.id,
        ).limit(remaining + 1)).all()
        if len(records) > remaining:
            return _hold("invoice_evidence_scope_limit")
        remaining -= len(records)
        for record in records:
            values = record.values
            if (not isinstance(values, dict) or _reference(values) != reference
                    or str(values.get("claim_reference", "")).strip() != normalized["claim_reference"]
                    or str(values.get("service_code", "")).strip() != normalized["service_code"]):
                continue
            if match is not None:
                return _hold("invoice_line_ambiguous")
            if not _attested(record) or values.get("amount_basis") != basis:
                return _hold("invoice_line_basis_or_provenance_mismatch")
            try:
                matched = normalize(values) == normalized
            except ClaimValidationError:
                matched = False
            if not matched:
                return _hold("invoice_line_identity_or_amount_mismatch")
            match = {"attachment_id": link.id, "document_id": invoice.id,
                     "document_sha256": invoice.sha256, "record_id": record.id,
                     "locator": record.locator}
    if match is None:
        return _hold("independent_invoice_line_missing")
    proof = {"schema": 1, "amount_basis": basis, "claim_record_id": source_record.id,
             "claim_document_sha256": source_doc.sha256, "invoice": match}
    if mapping_sha is not None:
        proof.update(schema=2, claim_mapping_sha256=mapping_sha)
    proof["fingerprint"] = _proof_fingerprint(proof)
    if basis == "NET":
        return _hold("net_policy_not_supported", proof=proof)
    return {"status": "pass", "reason": "exact_gross_invoice_line", "proof": proof}


def verify_marked_gross_proof(claim, findings):
    """Check the frozen evidence witness at G5 verification and G7 replay."""
    raw = getattr(claim, "source_values", None)
    if not _markers(raw):
        return True
    if raw.get("amount_basis") != "GROSS" or _reference(raw) is None:
        return False
    if not isinstance(findings, list):
        return False
    candidates = [finding for finding in findings if isinstance(finding, dict)
                  and finding.get("agent") == "evidence" and finding.get("status") == "pass"]
    if len(candidates) != 1:
        return False
    finding = candidates[0]
    proof = finding.get("invoice_line_proof")
    if not isinstance(proof, dict) or type(proof.get("schema")) is not int:
        return False
    keys = {"schema", "amount_basis", "claim_record_id", "claim_document_sha256", "invoice", "fingerprint"}
    if proof["schema"] == 2:
        if not _digest(proof.get("claim_mapping_sha256")):
            return False
        keys.add("claim_mapping_sha256")
    elif proof["schema"] != 1:
        return False
    if (set(proof) != keys or proof["amount_basis"] != "GROSS"
            or proof["claim_record_id"] != claim.extracted_record_id
            or not _digest(proof["claim_document_sha256"]) or not _digest(proof["fingerprint"])):
        return False
    invoice = proof["invoice"]
    if (not isinstance(invoice, dict) or set(invoice) != {"attachment_id", "document_id",
            "document_sha256", "record_id", "locator"}
            or not all(isinstance(invoice[key], str) and 0 < len(invoice[key]) <= 36
                       for key in ("attachment_id", "document_id", "record_id"))
            or invoice["record_id"] == claim.extracted_record_id
            or finding.get("reference") != [invoice["attachment_id"]]
            or not _digest(invoice["document_sha256"])
            or invoice["document_sha256"] == proof["claim_document_sha256"]
            or not _valid_locator(invoice["locator"])):
        return False
    try:
        return proof["fingerprint"] == _proof_fingerprint(
            {key: value for key, value in proof.items() if key != "fingerprint"})
    except (TypeError, ValueError):
        return False
