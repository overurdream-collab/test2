"""Allow one append-only G5 successor per explicit G6 evidence request."""

from alembic import op
import sqlalchemy as sa

revision = "0021_g5_evidence_reaudit"
down_revision = "0020_master_data"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("audit_snapshots", sa.Column("reaudit_request_id", sa.String(36)))
    op.create_foreign_key("fk_g5_reaudit_request", "audit_snapshots", "governance_events",
                          ["reaudit_request_id"], ["id"])
    op.create_unique_constraint("uq_g5_reaudit_request", "audit_snapshots", ["reaudit_request_id"])
    op.create_index("uq_g5_original_claim_policy_snapshot", "audit_snapshots",
                    ["claim_id", "policy_fingerprint"], unique=True,
                    postgresql_where=sa.text("reaudit_request_id IS NULL"))
    op.drop_constraint("uq_g5_claim_policy_snapshot", "audit_snapshots", type_="unique")

    install_guard(op)


def install_guard(operations):
    # The existing tenant and immutability trigger remains in place. This
    # separate insert-only guard protects the new lineage boundary.
    operations.execute("""
      CREATE FUNCTION mcias_g5_reaudit_guard() RETURNS trigger AS $$
      BEGIN
        IF NEW.reaudit_request_id IS NULL THEN RETURN NEW; END IF;
        IF NOT EXISTS (
          SELECT 1 FROM governance_events r
          JOIN governance_cases g ON g.id=r.case_id
          JOIN audit_snapshots parent_audit ON parent_audit.id=g.audit_snapshot_id
          JOIN governance_events o ON o.case_id=g.id AND o.version=r.version-1
          JOIN ingestion_documents d ON d.id=o.evidence_document_id
          WHERE r.id=NEW.reaudit_request_id AND r.kind='request_reaudit'
            AND r.snapshot_id=parent_audit.id AND o.kind='object' AND o.snapshot_id=parent_audit.id
            AND parent_audit.claim_id=NEW.claim_id AND g.claim_id=NEW.claim_id
            AND r.organization_id=NEW.organization_id AND o.organization_id=NEW.organization_id
            AND g.organization_id=NEW.organization_id AND parent_audit.organization_id=NEW.organization_id
            AND d.organization_id=NEW.organization_id AND d.status='extracted'
            AND parent_audit.policy_id=NEW.policy_id AND parent_audit.policy_fingerprint=NEW.policy_fingerprint
            AND NEW.created_at>parent_audit.created_at AND parent_audit.calculation->>'status'='held'
            AND parent_audit.findings::jsonb @> '{"agents":[{"agent":"evidence","status":"hold",
                    "reason":"independent_invoice_line_missing"}]}'::jsonb
            AND NOT EXISTS (SELECT 1 FROM governance_events next
                            WHERE next.case_id=g.id AND next.version>r.version)
            AND EXISTS (
              SELECT 1 FROM jsonb_array_elements(NEW.findings::jsonb->'agents') AS f
              JOIN claim_attachments a ON a.id=f->'invoice_line_proof'->'invoice'->>'attachment_id'
              WHERE f->>'agent'='evidence' AND f->>'status'='pass'
                AND f->'invoice_line_proof'->>'amount_basis'='GROSS'
                AND f->'invoice_line_proof'->'invoice'->>'document_id'=d.id
                AND f->'invoice_line_proof'->'invoice'->>'document_sha256'=d.sha256
                AND a.claim_id=NEW.claim_id AND a.organization_id=NEW.organization_id
                AND a.ingestion_document_id=d.id AND a.document_sha256=d.sha256
            )
        ) THEN RAISE EXCEPTION 'G5 re-audit lineage or evidence mismatch'; END IF;
        RETURN NEW;
      END; $$ LANGUAGE plpgsql
    """)
    operations.execute("""
      CREATE TRIGGER trg_g5_reaudit_guard BEFORE INSERT ON audit_snapshots
      FOR EACH ROW EXECUTE FUNCTION mcias_g5_reaudit_guard()
    """)


def downgrade():
    raise RuntimeError("G5 re-audit lineage is immutable; restore a verified backup")
