"""Isolated administrative master data; grants and financial rules are unchanged."""
import sqlalchemy as sa
from alembic import op

revision = "0020_master_data"
down_revision = "0019_g4_xlsx_mapping"
branch_labels = depends_on = None


def _base():
    return (
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def _directory(table, key, length, *fields):
    op.create_table(
        f"master_{table}", *_base(), sa.Column(key, sa.String(length), nullable=False),
        *fields,
        sa.UniqueConstraint("organization_id", "id", name=f"uq_master_{table}_tenant"),
        sa.UniqueConstraint("organization_id", key, name=f"uq_master_{table}_{key}"),
    )


def _dated(table, key, other_id, other_table, scope=()):
    op.create_table(
        f"master_{table}", *_base(),
        sa.Column("beneficiary_id", sa.String(36), nullable=False),
        sa.Column(other_id, sa.String(36), nullable=False), *scope,
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_until", sa.Date(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(("organization_id", "beneficiary_id"),
                                ("master_beneficiaries.organization_id", "master_beneficiaries.id"),
                                name=f"fk_master_{key}_beneficiary"),
        sa.ForeignKeyConstraint(("organization_id", other_id),
                                (f"master_{other_table}.organization_id", f"master_{other_table}.id"),
                                name=f"fk_master_{key}_directory"),
        sa.ForeignKeyConstraint(("organization_id", "evidence_sha256"),
                                ("ingestion_documents.organization_id", "ingestion_documents.sha256"),
                                name=f"fk_master_{key}_evidence"),
        sa.CheckConstraint("effective_from < effective_until", name=f"ck_master_{key}_dates"),
        sa.UniqueConstraint("organization_id", "beneficiary_id", other_id,
                            *(field.name for field in scope),
                            "effective_from", "effective_until", "evidence_sha256",
                            name=f"uq_master_{key}_source"),
    )
    op.create_index(f"ix_master_{key}_lookup", f"master_{table}",
                    ["organization_id", "beneficiary_id", "effective_from"])


def upgrade():
    def directory_metadata():
        return (sa.Column("display_name", sa.String(200), nullable=False),
                sa.Column("version", sa.Integer(), nullable=False))

    _directory("insurers", "code", 80, *directory_metadata())
    _directory("providers", "code", 80, *directory_metadata(),
               sa.Column("kind", sa.String(24), nullable=False),
               sa.CheckConstraint("kind IN ('hospital','clinic','laboratory','radiology','pharmacy','other')",
                                  name="ck_master_provider_kind"))
    _directory("families", "code", 80)
    _directory("beneficiaries", "token", 128)
    _dated("family_memberships", "membership", "family_id", "families")
    _dated("coverage", "coverage", "insurer_id", "insurers",
           (sa.Column("contract_number", sa.String(120), nullable=False),))
    permissions = sa.table("permissions", sa.column("id", sa.String), sa.column("code", sa.String))
    op.bulk_insert(permissions, [
        {"id": "1bf2821a-6f17-495c-886f-9210643066cf", "code": "master_data.read"},
        {"id": "54e9440a-2549-4224-877e-841d9255755a", "code": "master_data.write"},
    ])


def downgrade():
    raise RuntimeError("Master data downgrade is disabled: restore the pre-upgrade encrypted backup.")
