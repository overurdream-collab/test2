"""Pin explicit G4 XLSX mappings to their immutable source batch."""
import sqlalchemy as sa
from alembic import op

revision = "0019_g4_xlsx_mapping"
down_revision = "0018_claim_query_indexes"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "claim_xlsx_mappings",
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("claim_batches.id"), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("ingestion_jobs.id"), nullable=False),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
    )
    op.execute("""
      CREATE FUNCTION mcias_g4_guard_mapping() RETURNS trigger AS $$
      BEGIN
        IF TG_OP IN ('UPDATE', 'DELETE') THEN
          RAISE EXCEPTION 'G4 source mapping is immutable';
        END IF;
        IF NOT EXISTS (
          SELECT 1 FROM claim_batches b
          JOIN ingestion_jobs j ON j.document_id=b.ingestion_document_id
            AND j.organization_id=b.organization_id
          WHERE b.id=NEW.batch_id AND j.id=NEW.job_id
        ) THEN
          RAISE EXCEPTION 'G4 mapping does not match the source batch';
        END IF;
        RETURN NEW;
      END;
      $$ LANGUAGE plpgsql
    """)
    op.execute("""
      CREATE TRIGGER trg_g4_claim_xlsx_mappings
      BEFORE INSERT OR UPDATE OR DELETE ON claim_xlsx_mappings
      FOR EACH ROW EXECUTE FUNCTION mcias_g4_guard_mapping()
    """)


def downgrade():
    raise RuntimeError("Downgrading would discard confirmed import provenance; restore a backup instead.")
