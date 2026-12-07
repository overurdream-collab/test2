"""Tenant-isolated G4 batch and claim API."""
import json
from typing import Literal
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from mcias.app import get_db
from mcias.auth import resolve_user
from mcias.tenant import require_organization
from mcias.models_claims import ClaimBatch, ClaimEntry, ClaimAttachment
from mcias.claim_batches import BatchConflict, stage, preview, resume, attach, source_columns
from mcias.claim_normalization import FIELDS
from mcias.claim_template_g4 import render_claim_template

router=APIRouter(prefix="/api/v1/claims",tags=["claims"])

def _actor(db,authorization,permission):
    user,_=resolve_user(db,authorization)
    if not user.organization_id:
        raise HTTPException(403,"organization required")
    require_organization(db,user,user.organization_id,permission)
    return user

def _run(db,fn):
    try:
        return fn()
    except BatchConflict as exc:
        db.rollback()
        raise HTTPException(409,str(exc)) from exc
    except __import__("sqlalchemy").exc.IntegrityError as exc:
        db.rollback()
        raise HTTPException(409,"claim integrity constraint") from exc

@router.get("/templates/claims.xlsx")
def claim_template(lang: Literal["ar", "en"] = Query("ar"),
                   authorization: str | None = Header(default=None),
                   db: Session = Depends(get_db)):
    _actor(db, authorization, "claims.import")
    return Response(render_claim_template(lang),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="MCIAS-Claims-Template.xlsx"',
                 "Cache-Control": "no-store"})


@router.post("/batches/from-document/{document_id}",status_code=201)
def create_batch(document_id: str,authorization: str | None=Header(default=None),
                 db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.import")
    batch=_run(db,lambda:stage(db,actor,document_id))
    return {"id":batch.id,"status":batch.status,"record_count":batch.record_count}

@router.get("/batches/from-document/{document_id}/xlsx-columns")
def inspect_xlsx_columns(document_id:str,response:Response,
                         authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.import")
    require_organization(db,actor,actor.organization_id,"ingestion.read")
    response.headers["Cache-Control"]="no-store"
    return _run(db,lambda:source_columns(db,actor,document_id))


@router.post("/batches/from-document/{document_id}/mapped-xlsx",status_code=201)
async def create_mapped_xlsx_batch(document_id:str,request:Request,
                                   authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.import")
    require_organization(db,actor,actor.organization_id,"ingestion.read")
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>1_000_000:
            raise HTTPException(413,"column mapping too large")
        data.extend(chunk)
    try:
        body=json.loads(data)
    except (ValueError, RecursionError):
        raise HTTPException(400,"invalid column mapping") from None
    if not isinstance(body,dict) or set(body)!={"job_id","worksheets"}:
        raise HTTPException(400,"invalid column mapping")
    job_id, sheets=body["job_id"],body["worksheets"]
    if (not isinstance(job_id,str) or not 1<=len(job_id)<=36
            or not isinstance(sheets,dict) or not 1<=len(sheets)<=50
            or any(index not in {str(n) for n in range(1,51)} or not isinstance(fields,dict)
                   or set(fields)!=set(FIELDS)
                   or any(not isinstance(header,str) or not 1<=len(header)<=256
                          for header in fields.values())
                   for index,fields in sheets.items())):
        raise HTTPException(400,"invalid column mapping")
    batch=_run(db,lambda:stage(db,actor,document_id,columns=sheets,expected_job_id=job_id))
    return {"id":batch.id,"status":batch.status,"record_count":batch.record_count}


@router.get("/batches/{batch_id}/line-checks")
def line_checks(batch_id:str,response:Response,limit:int=Query(default=25,ge=1,le=100),
                offset:int=Query(default=0,ge=0),authorization:str|None=Header(default=None),
                db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.read")
    response.headers["Cache-Control"]="no-store"
    return _run(db,lambda:preview(db,actor,batch_id,limit,offset,include_reference=False))


@router.get("/batches/{batch_id}/preview")
def batch_preview(batch_id:str,limit:int=Query(default=100,ge=1,le=500),
                  offset:int=Query(default=0,ge=0),
                  authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.read")
    return _run(db,lambda:preview(db,actor,batch_id,limit,offset))

@router.post("/batches/{batch_id}/resume")
def resume_batch(batch_id:str,chunk_size:int=Query(default=100,ge=1,le=1000),
                 authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.import")
    return _run(db,lambda:resume(db,actor,batch_id,chunk_size))

@router.get("/batches/{batch_id}")
def get_batch(batch_id:str,authorization:str|None=Header(default=None),
              db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.read")
    batch=db.get(ClaimBatch,batch_id)
    if batch is None or batch.organization_id!=actor.organization_id:
        raise HTTPException(404,"batch not found")
    return {"id":batch.id,"status":batch.status,"record_count":batch.record_count,
            "imported_count":batch.imported_count,"source_sha256":batch.source_sha256}

@router.get("/batches/{batch_id}/entries")
def batch_entries(batch_id:str,limit:int=Query(default=100,ge=1,le=500),
                  offset:int=Query(default=0,ge=0),
                  authorization:str|None=Header(default=None),db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.read")
    batch=db.get(ClaimBatch,batch_id)
    if batch is None or batch.organization_id!=actor.organization_id:
        raise HTTPException(404,"batch not found")
    entries=db.scalars(select(ClaimEntry).where(ClaimEntry.batch_id==batch.id,
        ClaimEntry.organization_id==actor.organization_id).order_by(ClaimEntry.id)
        .offset(offset).limit(limit)).all()
    return {"batch_id":batch.id,"entries":[{"id":c.id,"claim_reference":c.claim_reference,
        "source_locator":c.source_locator,"claimed_amount":str(c.claimed_amount),
        "currency":c.currency,"service_date":c.service_date.isoformat()} for c in entries]}

@router.post("/entries/{claim_id}/attachments/{document_id}",status_code=201)
def link_attachment(claim_id:str,document_id:str,authorization:str|None=Header(default=None),
                    db:Session=Depends(get_db)):
    actor=_actor(db,authorization,"claims.import")
    item=_run(db,lambda:attach(db,actor,claim_id,document_id))
    return {"id":item.id,"claim_id":item.claim_id,"document_sha256":item.document_sha256}
