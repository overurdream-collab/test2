"""Tenant-local master data. Recorded links are evidence, never an eligibility decision."""
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mcias.models import Base, now_utc, uid


class _MasterRecord:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)


class _DirectoryRecord(_MasterRecord):
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Insurer(_DirectoryRecord, Base):
    __tablename__ = "master_insurers"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_master_insurers_tenant"),
        UniqueConstraint("organization_id", "code", name="uq_master_insurers_code"),
    )


class Provider(_DirectoryRecord, Base):
    __tablename__ = "master_providers"
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_master_providers_tenant"),
        UniqueConstraint("organization_id", "code", name="uq_master_providers_code"),
        CheckConstraint("kind IN ('hospital','clinic','laboratory','radiology','pharmacy','other')",
                        name="ck_master_provider_kind"),
    )


class Beneficiary(_MasterRecord, Base):
    __tablename__ = "master_beneficiaries"
    token: Mapped[str] = mapped_column(String(128), nullable=False)
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_master_beneficiaries_tenant"),
        UniqueConstraint("organization_id", "token", name="uq_master_beneficiaries_token"),
    )


class Family(_MasterRecord, Base):
    __tablename__ = "master_families"
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_master_families_tenant"),
        UniqueConstraint("organization_id", "code", name="uq_master_families_code"),
    )


class _DatedRecord(_MasterRecord):
    beneficiary_id: Mapped[str] = mapped_column(String(36), nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_until: Mapped[date] = mapped_column(Date, nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _dated_constraints(key, other_id, table):
    return (
        ForeignKeyConstraint(("organization_id", "beneficiary_id"),
                             ("master_beneficiaries.organization_id", "master_beneficiaries.id"),
                             name=f"fk_master_{key}_beneficiary"),
        ForeignKeyConstraint(("organization_id", other_id),
                             (f"{table}.organization_id", f"{table}.id"),
                             name=f"fk_master_{key}_directory"),
        ForeignKeyConstraint(("organization_id", "evidence_sha256"),
                             ("ingestion_documents.organization_id", "ingestion_documents.sha256"),
                             name=f"fk_master_{key}_evidence"),
        CheckConstraint("effective_from < effective_until", name=f"ck_master_{key}_dates"),
        Index(f"ix_master_{key}_lookup", "organization_id", "beneficiary_id", "effective_from"),
    )


class FamilyMembership(_DatedRecord, Base):
    __tablename__ = "master_family_memberships"
    family_id: Mapped[str] = mapped_column(String(36), nullable=False)
    __table_args__ = (*_dated_constraints("membership", "family_id", "master_families"),
                      UniqueConstraint("organization_id", "beneficiary_id", "family_id",
                                       "effective_from", "effective_until", "evidence_sha256",
                                       name="uq_master_membership_source"))


class CoverageRecord(_DatedRecord, Base):
    __tablename__ = "master_coverage"
    insurer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    contract_number: Mapped[str] = mapped_column(String(120), nullable=False)
    __table_args__ = (*_dated_constraints("coverage", "insurer_id", "master_insurers"),
                      UniqueConstraint("organization_id", "beneficiary_id", "insurer_id", "contract_number",
                                       "effective_from", "effective_until", "evidence_sha256",
                                       name="uq_master_coverage_source"))
