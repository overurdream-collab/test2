"""Synthetic XLSX upload, mapping, row diagnostics, resume and tenant boundaries."""
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from mcias.app import app
from mcias.claim_normalization import FIELDS
from mcias.models import AuditLog, Permission, Role, RolePermission
from mcias.models_claims import ClaimBatch, ClaimEntry, ClaimXlsxMapping
from mcias.models_ingestion import ExtractedSourceRecord
from tests.test_g8_executive_http import auth, seed_executive


AR = dict(zip(FIELDS, ("مرجع", "مستفيد", "مزود", "خدمة", "تاريخ", "مبلغ", "عملة")))
EN = dict(zip(FIELDS, ("Batch reference", "Member ID", "Provider ID", "Service", "Date", "Charge", "Currency")))
NO_ECHO = "SYN-DO-NOT-ECHO-INPUT"
DATA = ("SYN-row-one", "000021", "SYN-P", "SYN-S", "2026-01-02", "9.1250", "YER")


def workbook(*, fault=None, repetitions=1):
    book = Workbook()
    sheet = book.active
    sheet.append([*AR.values(), "Extra note"])
    sheet.append([*DATA, NO_ECHO])
    if fault == "formula":
        sheet.append([*DATA[:5], "=1+2", "YER", NO_ECHO])
    elif fault == "bad_rows":
        for _ in range(repetitions):
            sheet.append([*DATA[:5], NO_ECHO, "YER", NO_ECHO])
    second = book.create_sheet("Synthetic bilingual")
    second.append(list(reversed(EN.values())))
    second.append(list(reversed(("SYN-row-two", *DATA[1:5], "1.3750", "USD"))))
    raw = BytesIO()
    book.save(raw)
    return raw.getvalue()


@pytest.fixture
def client_context(tmp_path, monkeypatch):
    db_url = f"sqlite+pysqlite:///{tmp_path / 'mapped.sqlite'}"
    seed_executive(db_url)
    engine = create_engine(db_url)
    with Session(engine) as db:
        role = db.scalar(select(Role).where(Role.code=="exec_test_analyst"))
        for code in ("claims.import", "claims.read", "ingestion.read", "ingestion.upload", "ingestion.reprocess"):
            perm = Permission(code=code)
            db.add(perm)
            db.flush()
            db.add(RolePermission(role_id=role.id, permission_id=perm.id))
        db.commit()
    for key, value in {"MCIAS_DATABASE_URL":db_url, "MCIAS_STORAGE_DIR":str(tmp_path/"storage"),
                       "MCIAS_STORAGE_KEY":"35"*32}.items():
        monkeypatch.setenv(key,value)
    with TestClient(app) as client:
        yield client, engine
    engine.dispose()


def upload(client, owner, raw, name="synthetic.xlsx"):
    reply = client.post(f"/api/v1/ingestion/uploads?filename={name}",headers=owner,content=raw)
    assert reply.status_code==200,reply.text
    result=reply.json()
    path=f"/api/v1/claims/batches/from-document/{result['document_id']}"
    return result,path


def checked_post(client,path,owner,job,columns=None):
    return client.post(path+"/mapped-xlsx",headers=owner,json={
        "job_id":job,"worksheets":columns if columns is not None else {"1":AR,"2":EN},
    })


def test_bilingual_multi_sheet_mapping_and_bounded_line_management(client_context):
    client,engine=client_context
    owner, foreign, limited=(auth(client,x) for x in ("owner","foreign","summary"))
    source,path=upload(client,owner,workbook(fault="bad_rows",repetitions=105))
    assert source["status"]=="extracted"
    assert client.get(path+"/xlsx-columns").status_code==401
    assert client.get(path+"/xlsx-columns",headers=limited).status_code==403
    assert client.get(path+"/xlsx-columns",headers=foreign).status_code==409
    columns=client.get(path+"/xlsx-columns",headers=owner)
    assert columns.status_code==200 and columns.headers["cache-control"]=="no-store"
    assert NO_ECHO not in columns.text
    meta=columns.json()
    assert meta["job_id"]==source["job_id"] and meta["source_sha256"]==source["sha256"]
    assert [(sheet["index"],set(sheet["columns"])) for sheet in meta["worksheets"]]==[
        (1,{*AR.values(),"Extra note"}),(2,set(EN.values()))]
    assert checked_post(client,path,foreign,meta["job_id"]).status_code==409
    assert checked_post(client,path,owner,meta["job_id"],{"1":AR}).status_code==409
    copied={**AR,"currency":AR["claim_reference"]}
    assert checked_post(client,path,owner,meta["job_id"],{"1":copied,"2":EN}).status_code==409
    unknown={**AR,"currency":NO_ECHO}
    wrong=checked_post(client,path,owner,meta["job_id"],{"1":unknown,"2":EN})
    assert wrong.status_code==409 and NO_ECHO not in wrong.text
    wrong=checked_post(client,path,owner,meta["job_id"],{"1":{**AR,"currency":[NO_ECHO]},"2":EN})
    assert wrong.status_code==400 and NO_ECHO not in wrong.text
    assert checked_post(client,path,owner,meta["job_id"],{"1":{**AR,"currency_default":"YER"},"2":EN}).status_code==400
    mapped=checked_post(client,path,owner,meta["job_id"])
    assert mapped.status_code==201,mapped.text
    batch=mapped.json()["id"]
    assert checked_post(client,path,owner,meta["job_id"]).json()["id"]==batch
    assert client.post(path,headers=owner).status_code==409
    assert checked_post(client,path,owner,meta["job_id"],{"1":AR,"2":{**EN,"currency":"Charge","claimed_amount":"Currency"}}).status_code==409
    prefix=f"/api/v1/claims/batches/{batch}"
    assert client.get(prefix+"/line-checks",headers=foreign).status_code==409
    assert client.get(prefix+"/line-checks",headers=limited).status_code==403
    page=client.get(prefix+"/line-checks?limit=5",headers=owner)
    assert page.status_code==200 and page.headers["cache-control"]=="no-store"
    assert "claim_reference" not in page.json()["rows"][0] and "SYN-row-one" not in page.text
    assert page.json()["rows"][1]["locator"]["row"]==3
    assert page.json()["rows"][1]["fields"]==["claimed_amount"]
    assert page.json()["rows"][1]["code"]=="invalid_amount"
    assert NO_ECHO not in page.text
    table_tail=client.get(prefix+"/line-checks?offset=105&limit=2",headers=owner).json()["rows"]
    assert [r["locator"]["index"] for r in table_tail]==[1,2]
    first=client.post(prefix+"/resume?chunk_size=1",headers=owner)
    assert first.status_code==200,first.text
    assert first.json()["status"]=="review_required" and first.json()["imported_count"]==1
    assert first.json()["rejected_count"]==105 and len(first.json()["rejected"])==100
    assert NO_ECHO not in first.text
    for _ in range(2):
        next_chunk=client.post(prefix+"/resume?chunk_size=1",headers=owner).json()
        assert next_chunk["imported_count"]==2 and next_chunk["rejected_count"]==105
        assert next_chunk["status"]=="review_required"
    with Session(engine) as db:
        m=db.get(ClaimXlsxMapping,batch)
        assert m.job_id==source["job_id"]
        logs=db.scalars(select(AuditLog).where(AuditLog.resource_id==batch)).all()
        assert all(NO_ECHO not in str(log.details) for log in logs)
        assert any(log.details.get("mapping_sha256")==m.sha256 for log in logs)
        entries=db.scalars(select(ClaimEntry).where(ClaimEntry.batch_id==batch).order_by(ClaimEntry.claim_reference)).all()
        assert [(x.beneficiary_token,x.currency,str(x.claimed_amount)) for x in entries]==[
            ("000021","YER","9.1250"),("000021","USD","1.3750")]
        assert entries[0].source_values["Extra note"]==NO_ECHO
        for claim in entries:
            original=db.get(ExtractedSourceRecord,claim.extracted_record_id)
            assert original.values==claim.source_values and original.locator==claim.source_locator


def test_quarantine_and_nonxlsx_remain_blocked_for_mapping(client_context):
    client,_=client_context
    owner=auth(client,"owner")
    report,path=upload(client,owner,workbook(fault="formula"))
    assert report["status"]=="review_required"
    assert client.get(path+"/xlsx-columns",headers=owner).status_code==409
    assert checked_post(client,path,owner,report["job_id"]).status_code==409
    report,path=upload(client,owner,b"test,data\nx,y\n",name="synthetic.csv")
    assert report["status"]=="extracted"
    assert client.get(path+"/xlsx-columns",headers=owner).status_code==409
    assert checked_post(client,path,owner,report["job_id"]).status_code==409


def test_stale_job_never_silently_imports_with_pinned_mapping(client_context):
    client,_=client_context
    owner=auth(client,"owner")
    source,path=upload(client,owner,workbook())
    second=client.post(f"/api/v1/ingestion/documents/{source['document_id']}/reprocess",headers=owner)
    assert second.status_code==200,second.text
    assert checked_post(client,path,owner,source["job_id"]).status_code==409
    batch=checked_post(client,path,owner,second.json()["job_id"])
    assert batch.status_code==201,batch.text
    assert client.post(f"/api/v1/ingestion/documents/{source['document_id']}/reprocess",headers=owner).status_code==200
    resume=client.post(f"/api/v1/claims/batches/{batch.json()['id']}/resume",headers=owner)
    assert resume.status_code==409
    assert "source job changed" in resume.text


def test_mapping_cannot_infer_dates_currencies_or_amounts(client_context):
    client,engine=client_context
    owner=auth(client,"owner")
    book=Workbook()
    sheet=book.active
    sheet.append(list(EN.values()))
    sheet.append(["SYN-R1","001","P","S","01/02/2026","10","USD"])
    sheet.append(["SYN-R2","002","P","S","2026-02-01","10",None])
    sheet.append(["SYN-R3","003","P","S","2026-02-01","10.00001","USD"])
    buf=BytesIO()
    book.save(buf)
    source,path=upload(client,owner,buf.getvalue())
    mapped=checked_post(client,path,owner,source["job_id"],{"1":EN})
    assert mapped.status_code==201,mapped.text
    result=client.post(f"/api/v1/claims/batches/{mapped.json()['id']}/resume",headers=owner).json()
    assert result["imported_count"]==0 and result["rejected_count"]==3
    assert [(x["code"],x["fields"]) for x in result["rejected"]]==[
        ("invalid_date",["service_date"]),("missing_required",["currency"]),
        ("amount_range_or_precision",["claimed_amount"])]
    with Session(engine) as db:
        assert db.get(ClaimBatch,mapped.json()["id"]).status=="review_required"
