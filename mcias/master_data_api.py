"""Explicitly granted, non-authoritative insurer and temporal master data."""
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mcias.app import get_db
from mcias.auth import resolve_user
from mcias.models import AuditLog, SourceFile, now_utc
from mcias.models_ingestion import IngestionDocument
from mcias.models_master_data import Beneficiary, CoverageRecord, Family, FamilyMembership, Insurer, Provider
from mcias.tenant import require_organization


class _PrivateValidationRoute(APIRoute):
    def get_route_handler(self):
        default = super().get_route_handler()

        async def route(request: Request):
            try:
                return await default(request)
            except RequestValidationError:
                # Avoid returning beneficiary codes, source references, or unknown input fields.
                raise HTTPException(422, "invalid master data request") from None

        return route


router = APIRouter(prefix="/master-data", tags=["master data"], route_class=_PrivateValidationRoute)
DB = Annotated[Session, Depends(get_db)]
Auth = Annotated[str | None, Header()]
Code = Annotated[str, StringConstraints(min_length=1, max_length=80,
                                       pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]
Token = Annotated[str, StringConstraints(min_length=1, max_length=128,
                                        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200,
                                        pattern=r"^[^\x00-\x1f\x7f]+$")]
ContractNumber = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120,
                                                 pattern=r"^[^\x00-\x1f\x7f]+$")]
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ProviderKind = Literal["hospital", "clinic", "laboratory", "radiology", "pharmacy", "other"]
Entity = Literal["insurers", "providers", "beneficiaries", "families", "memberships", "coverage"]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InsurerInput(_Input):
    code: Code
    display_name: Label


class ProviderInput(InsurerInput):
    kind: ProviderKind


class DirectoryUpdate(_Input):
    expected_version: int = Field(ge=1, le=2_000_000_000, strict=True)
    display_name: Label


class BeneficiaryInput(_Input):
    token: Token


class FamilyInput(_Input):
    code: Code


class _DatedInput(_Input):
    beneficiary_id: UUID
    evidence_sha256: Hash
    effective_from: date
    effective_until: date


class MembershipInput(_DatedInput):
    family_id: UUID


class CoverageInput(_DatedInput):
    insurer_id: UUID
    contract_number: ContractNumber


class ExactLookup(_Input):
    code: Token


class Withdrawal(_Input):
    reason: Literal["duplicate", "source_corrected", "recorded_in_error"]


_DATED_FIELDS = ("beneficiary_id", "evidence_sha256", "effective_from", "effective_until", "withdrawn_at")
_RESOURCES = {
    "insurers": (Insurer, ("code", "display_name", "version")),
    "providers": (Provider, ("code", "display_name", "version", "kind")),
    "families": (Family, ("code",)),
    "beneficiaries": (Beneficiary, ("token",)),
    "memberships": (FamilyMembership, (*_DATED_FIELDS, "family_id")),
    "coverage": (CoverageRecord, (*_DATED_FIELDS, "insurer_id", "contract_number")),
}


def _actor(db, authorization, operation):
    actor, _ = resolve_user(db, authorization)
    require_organization(db, actor, actor.organization_id, f"master_data.{operation}")
    return actor


def _scope(model, actor):
    return select(model).where(model.organization_id == actor.organization_id)


def _public(row, kind):
    projected = {field: getattr(row, field) for field in ("id", "created_at", *_RESOURCES[kind][1])}
    if kind in ("memberships", "coverage"):
        projected["authority"] = "recorded_only"
    return projected


def _audit(db, actor, kind, record_id, action, **details):
    db.add(AuditLog(actor_id=actor.id, action=f"master_data.{action}", resource_type=f"master.{kind}",
                    resource_id=record_id, details={"organization_id": actor.organization_id, **details}))


def _insert(db, actor, kind, payload):
    model = _RESOURCES[kind][0]
    values = payload.model_dump(mode="json")
    if isinstance(payload, _DatedInput):
        if payload.effective_from >= payload.effective_until:
            raise HTTPException(422, "invalid effective dates")
        # Only attach an original with matching hashes in the actor's own registry. This does
        # not verify the patient's entitlement or certify the contents of the source.
        evidence = db.scalar(select(IngestionDocument.id).join(SourceFile, SourceFile.id == IngestionDocument.source_id)
                             .where(IngestionDocument.organization_id == actor.organization_id,
                                    IngestionDocument.sha256 == payload.evidence_sha256,
                                    SourceFile.sha256 == payload.evidence_sha256,
                                    IngestionDocument.status == "extracted"))
        if evidence is None:
            raise HTTPException(404, "extracted evidence not found")
        values.update(effective_from=payload.effective_from, effective_until=payload.effective_until)
        for key, target in (("beneficiary_id", Beneficiary),
                            ("family_id", Family), ("insurer_id", Insurer)):
            if key in values and db.scalar(_scope(target, actor).where(target.id == values[key])) is None:
                raise HTTPException(404, "linked master record not found")
    row = model(organization_id=actor.organization_id, **values)
    try:
        db.add(row)
        db.flush()
        _audit(db, actor, kind, row.id, "created")
        result = _public(row, kind)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "duplicate or invalid master data reference") from None
    return result


@router.post("/insurers", status_code=201)
def add_insurer(payload: InsurerInput, db: DB, authorization: Auth = None):
    return _insert(db, _actor(db, authorization, "write"), "insurers", payload)


@router.post("/providers", status_code=201)
def add_provider(payload: ProviderInput, db: DB, authorization: Auth = None):
    return _insert(db, _actor(db, authorization, "write"), "providers", payload)


@router.post("/beneficiaries", status_code=201)
def add_beneficiary(payload: BeneficiaryInput, db: DB, authorization: Auth = None):
    return _insert(db, _actor(db, authorization, "write"), "beneficiaries", payload)


@router.post("/families", status_code=201)
def add_family(payload: FamilyInput, db: DB, authorization: Auth = None):
    return _insert(db, _actor(db, authorization, "write"), "families", payload)


@router.post("/memberships", status_code=201)
def add_membership(payload: MembershipInput, db: DB, authorization: Auth = None):
    return _insert(db, _actor(db, authorization, "write"), "memberships", payload)


@router.post("/coverage", status_code=201)
def add_coverage(payload: CoverageInput, db: DB, authorization: Auth = None):
    return _insert(db, _actor(db, authorization, "write"), "coverage", payload)


@router.get("/{kind}")
def list_records(kind: Entity, db: DB, authorization: Auth = None,
                 beneficiary_id: UUID | None = None, at: date | None = None,
                 limit: int = Query(25, ge=1, le=100), after: UUID | None = None):
    actor = _actor(db, authorization, "read")
    model = _RESOURCES[kind][0]
    query = _scope(model, actor)
    if beneficiary_id is not None or at is not None:
        if kind not in ("memberships", "coverage"):
            raise HTTPException(422, "dated filters require coverage or memberships")
        if beneficiary_id is not None:
            query = query.where(model.beneficiary_id == str(beneficiary_id))
        if at is not None:
            query = query.where(model.effective_from <= at, model.effective_until > at,
                                model.withdrawn_at.is_(None))
    if after is not None:
        query = query.where(model.id > str(after))
    rows = db.scalars(query.order_by(model.id).limit(limit + 1)).all()
    return {"items": [_public(row, kind) for row in rows[:limit]],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
            "institutionally_accepted": False}


@router.post("/{kind}/search")
def search_directory(kind: Literal["insurers", "providers", "beneficiaries", "families"],
                     payload: ExactLookup, db: DB, authorization: Auth = None):
    """Exact, indexed lookup. Keep beneficiary tokens out of request URLs."""
    actor = _actor(db, authorization, "read")
    model = _RESOURCES[kind][0]
    key = model.token if kind == "beneficiaries" else model.code
    row = db.scalar(_scope(model, actor).where(key == payload.code))
    return {"items": [_public(row, kind)] if row else [], "next_cursor": None,
            "institutionally_accepted": False}


@router.get("/{kind}/{record_id}")
def get_record(kind: Entity, record_id: UUID, db: DB, authorization: Auth = None):
    actor = _actor(db, authorization, "read")
    model = _RESOURCES[kind][0]
    row = db.scalar(_scope(model, actor).where(model.id == str(record_id)))
    if row is None:
        raise HTTPException(404, "master record not found")
    return _public(row, kind)


@router.patch("/{kind}/{record_id}")
def rename_directory(kind: Literal["insurers", "providers"], record_id: UUID, payload: DirectoryUpdate,
                     db: DB, authorization: Auth = None):
    actor = _actor(db, authorization, "write")
    model = _RESOURCES[kind][0]
    row = db.scalar(_scope(model, actor).where(model.id == str(record_id)).with_for_update())
    if row is None:
        raise HTTPException(404, "master record not found")
    updated = db.execute(update(model).where(model.id == str(record_id), model.organization_id == actor.organization_id,
                                             model.version == payload.expected_version)
                         .values(display_name=payload.display_name, version=payload.expected_version + 1))
    if updated.rowcount != 1:
        raise HTTPException(409, "stale master data version")
    _audit(db, actor, kind, row.id, "renamed", version=payload.expected_version + 1)
    result = _public(row, kind)
    db.commit()
    return result


@router.post("/{kind}/{record_id}/withdraw")
def withdraw_record(kind: Literal["memberships", "coverage"], record_id: UUID, payload: Withdrawal,
                    db: DB, authorization: Auth = None):
    actor = _actor(db, authorization, "write")
    model = _RESOURCES[kind][0]
    row = db.scalar(_scope(model, actor).where(model.id == str(record_id)).with_for_update())
    if row is None:
        raise HTTPException(404, "master record not found")
    result = db.execute(update(model).where(model.id == str(record_id), model.organization_id == actor.organization_id,
                                            model.withdrawn_at.is_(None)).values(withdrawn_at=now_utc()))
    if result.rowcount != 1:
        raise HTTPException(409, "record already withdrawn")
    _audit(db, actor, kind, row.id, "withdrawn", reason=payload.reason)
    public = _public(row, kind)
    db.commit()
    return public
