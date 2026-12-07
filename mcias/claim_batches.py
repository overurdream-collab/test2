"""G4 batch import with explicit staging, row-level rejection, and idempotent resume."""
from sqlalchemy import select, func
from mcias.models import AuditLog
from mcias.models_ingestion import IngestionDocument, IngestionJob, ExtractedSourceRecord, QuarantineItem
from mcias.models_claims import ClaimBatch, ClaimEntry, ClaimAttachment, ClaimXlsxMapping
from mcias.claim_normalization import FIELDS, ClaimValidationError
from mcias.claim_xlsx_mapping import (
    InvalidMapping, digest_mapping, normalize_source, records_for_sheets, verify_columns,
)

MAX_INLINE_ISSUES = 100

class BatchConflict(ValueError):
    pass

def _document(db,org,document_id,*,lock=False):
    query=select(IngestionDocument).where(
        IngestionDocument.id==document_id, IngestionDocument.organization_id==org)
    if lock:
        query=query.with_for_update()
    document=db.scalar(query)
    if document is None or document.organization_id!=org:
        raise BatchConflict("source document not accessible")
    return document

def _job(db,org,document_id):
    jobs=db.scalars(select(IngestionJob).where(IngestionJob.organization_id==org,
        IngestionJob.document_id==document_id).order_by(IngestionJob.created_at.desc(), IngestionJob.id.desc()).limit(1)).all()
    if not jobs:
        raise BatchConflict("no extraction job")
    return jobs[0]

def _verified_job(db,doc):
    job=_job(db,doc.organization_id,doc.id)
    if doc.status!="extracted" or job.status!="extracted" or not job.manifest.get("complete"):
        raise BatchConflict("source extraction incomplete or quarantined")
    if db.scalar(select(QuarantineItem.id).where(QuarantineItem.job_id==job.id).limit(1)):
        raise BatchConflict("source has quarantine items")
    return job


def source_columns(db, actor, document_id):
    doc=_document(db,actor.organization_id,document_id)
    job=_verified_job(db,doc)
    if job.manifest.get("format") != "xlsx":
        raise BatchConflict("explicit column mapping requires XLSX")
    try:
        sheets=records_for_sheets(db,job)
    except InvalidMapping as exc:
        raise BatchConflict(str(exc)) from exc
    return {"document_id":doc.id,"job_id":job.id,"source_sha256":doc.sha256,
            "required_fields":list(FIELDS),
            "worksheets":[{"index":index,"columns":sorted(headers)}
                          for index,headers in sorted(sheets.items())]}


def stage(db,actor,document_id,*,columns=None,expected_job_id=None):
    if not actor.active or not actor.organization_id:
        raise BatchConflict("active organization required")
    doc=_document(db,actor.organization_id,document_id,lock=True)
    job=_verified_job(db,doc)
    if columns is not None and (job.manifest.get("format")!="xlsx" or expected_job_id!=job.id):
        raise BatchConflict("mapping requires the current verified XLSX job; reload columns")
    existing=db.scalar(select(ClaimBatch).where(ClaimBatch.organization_id==actor.organization_id,
                                                ClaimBatch.ingestion_document_id==doc.id))
    if existing:
        mapping=db.get(ClaimXlsxMapping,existing.id)
        if (mapping is None) != (columns is None) or (
                mapping is not None and (mapping.job_id!=job.id or mapping.columns!=columns)):
            raise BatchConflict("batch mapping already pinned; use a corrected source revision")
        return existing
    if columns is not None:
        try:
            verify_columns(db,job,columns)
        except InvalidMapping as exc:
            raise BatchConflict(str(exc)) from exc
    count=_source_record_count(db,job)
    if not count:
        raise BatchConflict("source has no extracted records")
    batch=ClaimBatch(organization_id=actor.organization_id,ingestion_document_id=doc.id,
        created_by=actor.id,source_sha256=doc.sha256,record_count=count,imported_count=0,status="staged")
    db.add(batch);db.flush()
    mapping_digest=None
    if columns is not None:
        mapping_digest=digest_mapping(actor.organization_id,doc.id,doc.sha256,job.id,columns)
        db.add(ClaimXlsxMapping(batch_id=batch.id,job_id=job.id,columns=columns,sha256=mapping_digest))
    db.add(AuditLog(actor_id=actor.id,action="claim_batch_staged",resource_type="claim_batch",
        resource_id=batch.id,details={"document_id":doc.id,"sha256":doc.sha256,"records":count,
                             **({"mapping_sha256":mapping_digest,"job_id":job.id} if mapping_digest else {})}))
    db.commit()
    return batch

def _source_mapping(db,batch,job):
    mapping=db.get(ClaimXlsxMapping,batch.id)
    if mapping is not None and (mapping.job_id!=job.id or mapping.sha256!=digest_mapping(
            batch.organization_id,batch.ingestion_document_id,batch.source_sha256,job.id,mapping.columns)):
        raise BatchConflict("pinned XLSX mapping or source job changed")
    return mapping


def _source_record_count(db,job):
    return db.scalar(select(func.count()).select_from(ExtractedSourceRecord).where(
        ExtractedSourceRecord.job_id==job.id))


def _records(job, mapping):
    stmt=select(ExtractedSourceRecord).where(ExtractedSourceRecord.job_id==job.id)
    if mapping is not None:
        stmt=stmt.order_by(ExtractedSourceRecord.locator["index"].as_integer(),
                           ExtractedSourceRecord.locator["row"].as_integer())
    return stmt.order_by(ExtractedSourceRecord.id)


def _values(record, mapping):
    try:
        return normalize_source(record,mapping)
    except InvalidMapping as exc:
        raise BatchConflict(str(exc)) from exc


def _safe_locator(record):
    locator=record.locator if isinstance(record.locator,dict) else {}
    kind=locator.get("kind")
    return {"kind":kind if kind in ("sheet","row","page","file","image","cell","block") else None,
            **{key:locator[key] for key in ("index","row","column")
               if type(locator.get(key)) is int}}


def _line_issue(record,exc):
    # Machine-readable diagnostics and physical source position, never cell values.
    return {"record_id":record.id,"locator":_safe_locator(record),"reason":str(exc),
            "code":exc.code,"fields":list(exc.fields)}


def preview(db,actor,batch_id,limit=100,offset=0,*,include_reference=True):
    batch=db.get(ClaimBatch,batch_id)
    if batch is None or batch.organization_id!=actor.organization_id:
        raise BatchConflict("batch not accessible")
    job=_job(db,actor.organization_id,batch.ingestion_document_id)
    mapping=_source_mapping(db,batch,job)
    records=db.scalars(_records(job,mapping).offset(offset).limit(limit)).all()
    results=[]
    for record in records:
        try:
            normalized=_values(record,mapping)
            results.append({"record_id":record.id,
                            "locator":record.locator if include_reference else _safe_locator(record),"valid":True,
                            **({"claim_reference":normalized["claim_reference"]} if include_reference else {})})
        except ClaimValidationError as exc:
            results.append({"valid":False,**_line_issue(record,exc)})
    return {"batch_id":batch.id,"record_count":batch.record_count,"rows":results}

def resume(db,actor,batch_id,chunk_size=100):
    if not actor.active or not actor.organization_id:
        raise BatchConflict("active organization required")
    batch=db.scalar(select(ClaimBatch).where(ClaimBatch.id==batch_id, ClaimBatch.organization_id==actor.organization_id).with_for_update())
    if batch is None or batch.organization_id!=actor.organization_id:
        raise BatchConflict("batch not accessible")
    if batch.status=="imported":
        return {"batch_id":batch.id,"status":batch.status,"imported_count":batch.imported_count}
    if batch.status not in ("staged","importing","review_required"):
        raise BatchConflict("invalid batch state")
    # The ingest reprocessing path uses the same document lock.
    doc=_document(db,actor.organization_id,batch.ingestion_document_id,lock=True)
    if doc.sha256!=batch.source_sha256 or doc.status!="extracted":
        raise BatchConflict("source changed or incomplete")
    job=_verified_job(db,doc)
    mapping=_source_mapping(db,batch,job)
    if _source_record_count(db,job)!=batch.record_count:
        raise BatchConflict("source record count changed")
    records=db.scalars(_records(job,mapping).execution_options(yield_per=256))
    already=set(db.scalars(select(ClaimEntry.extracted_record_id).where(ClaimEntry.batch_id==batch.id)).all())
    if chunk_size<=0 or chunk_size>1000:
        raise BatchConflict("invalid chunk size")
    accepted=0
    rejected=[]
    rejected_count=0
    for record in records:
        if record.id in already:
            continue
        try:
            values=_values(record,mapping)
        except ClaimValidationError as exc:
            rejected_count+=1
            if len(rejected)<MAX_INLINE_ISSUES:
                rejected.append(_line_issue(record,exc))
            continue
        if accepted>=chunk_size:
            continue
        accepted+=1
        db.add(ClaimEntry(organization_id=actor.organization_id,batch_id=batch.id,
            extracted_record_id=record.id,source_locator=record.locator,source_values=record.values,**values))
        batch.imported_count+=1
    db.flush()
    batch.imported_count=db.scalar(select(func.count()).select_from(ClaimEntry).where(ClaimEntry.batch_id==batch.id))
    batch.status="review_required" if rejected_count else ("imported" if batch.imported_count==batch.record_count else "importing")
    db.add(AuditLog(actor_id=actor.id,action="claim_batch_resumed",resource_type="claim_batch",
        resource_id=batch.id,details={"imported":batch.imported_count,"rejected_count":rejected_count,
                                       "status":batch.status}))
    db.commit()
    return {"batch_id":batch.id,"status":batch.status,"imported_count":batch.imported_count,
            "record_count":batch.record_count,"rejected_count":rejected_count,"rejected":rejected}

def attach(db,actor,claim_id,document_id):
    claim=db.get(ClaimEntry,claim_id)
    if claim is None or claim.organization_id!=actor.organization_id:
        raise BatchConflict("claim not accessible")
    doc=_document(db,actor.organization_id,document_id)
    if doc.status not in ("extracted","review_required"):
        raise BatchConflict("attachment source is not processed")
    existing=db.scalar(select(ClaimAttachment).where(ClaimAttachment.claim_id==claim.id,
        ClaimAttachment.ingestion_document_id==doc.id))
    if existing:
        return existing
    link=ClaimAttachment(organization_id=actor.organization_id,claim_id=claim.id,
        ingestion_document_id=doc.id,document_sha256=doc.sha256,linked_by=actor.id)
    db.add(link);db.flush()
    db.add(AuditLog(actor_id=actor.id,action="claim_attachment_linked",resource_type="claim_attachment",
        resource_id=link.id,details={"claim_id":claim.id,"document_id":doc.id,"sha256":doc.sha256}))
    db.commit()
    return link
