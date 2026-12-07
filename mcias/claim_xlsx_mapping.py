"""Explicit, tenant-scoped mapping over original G2 XLSX source headers."""
from hashlib import sha256
import json

from sqlalchemy import select

from mcias.claim_normalization import FIELDS, normalize
from mcias.models_ingestion import ExtractedSourceRecord


class InvalidMapping(ValueError):
    pass


def records_for_sheets(db, job):
    stmt = (
        select(ExtractedSourceRecord.locator, ExtractedSourceRecord.values)
        .where(ExtractedSourceRecord.job_id == job.id)
        .execution_options(yield_per=100)
    )
    sheets = {}
    for locator, values in db.execute(stmt):
        if (not isinstance(locator,dict) or locator.get("kind") != "sheet"
                or type(locator.get("index")) is not int or not 1 <= locator["index"] <= 50
                or type(locator.get("row")) is not int or locator["row"] < 2
                or not isinstance(values, dict)):
            raise InvalidMapping("invalid spreadsheet source coordinates")
        index = locator["index"]
        headers = set(values)
        if (not 1 <= len(headers) <= 256
                or any(not isinstance(h, str) or not h or len(h) > 256 for h in headers)):
            raise InvalidMapping("spreadsheet headers exceed mapping limits")
        if index not in sheets:
            sheets[index] = headers
        elif sheets[index] != headers:
            raise InvalidMapping("inconsistent headers within worksheet")
    if not sheets:
        raise InvalidMapping("spreadsheet has no mappable records")
    return sheets


def verify_columns(db, job, requested):
    sheets = records_for_sheets(db, job)
    if set(requested) != {str(index) for index in sheets}:
        raise InvalidMapping("confirm column mapping for each worksheet with records")
    for index, headers in sheets.items():
        columns = requested[str(index)]
        if set(columns) != set(FIELDS):
            raise InvalidMapping("confirm each canonical column exactly once")
        if len(set(columns.values())) != len(FIELDS) or not set(columns.values()) <= headers:
            raise InvalidMapping("mapped columns must be distinct source headers on the worksheet")


def digest_mapping(organization_id, document_id, source_sha256, job_id, columns):
    payload = [1, organization_id, document_id, source_sha256, job_id, columns]
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def normalize_source(record, mapping):
    if mapping is None:
        return normalize(record.values)
    locator = record.locator
    if not isinstance(locator,dict) or not isinstance(record.values,dict):
        raise InvalidMapping("record does not match pinned column mapping")
    sheet = mapping.columns.get(str(locator.get("index")))
    if locator.get("kind") != "sheet" or not sheet or not set(sheet.values()) <= set(record.values):
        raise InvalidMapping("record does not match pinned column mapping")
    return normalize({field: record.values[header] for field, header in sheet.items()})
