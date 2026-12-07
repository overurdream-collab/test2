"""Controlled two-session races for G6 case creation on actual PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
import os
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session

from mcias.governance_g6 import GovernanceBlocked, append_event, open_case
from mcias.models import AuditLog, Base, Organization, Permission, Role, RolePermission, SourceFile, User, UserRole, now_utc
from mcias.models_audit import AuditSnapshot
from mcias.models_claims import ClaimBatch, ClaimEntry
from mcias.models_governance_g6 import GovernanceCase, GovernanceEvent
from mcias.models_ingestion import ExtractedSourceRecord, IngestionDocument, IngestionJob

pytestmark = pytest.mark.skipif(not os.getenv("MCIAS_TEST_DATABASE_URL"), reason="PostgreSQL required")


@pytest.fixture
def scenario():
    engine = create_engine(os.environ["MCIAS_TEST_DATABASE_URL"])
    schema = "g6_" + uuid4().hex
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    isolated = engine.execution_options(schema_translate_map={None: schema})
    try:
        Base.metadata.create_all(isolated)
        with Session(isolated, expire_on_commit=False) as db:
            org = Organization(name="Synthetic G6")
            source = SourceFile(storage_key="synthetic", sha256="a"*64, original_filename="synthetic.xlsx")
            role = Role(code="synthetic-reviewer")
            permissions = [Permission(code=code) for code in ("claims.read", "governance.reaudit")]
            db.add_all([org, source, role, *permissions]); db.flush()
            users = [User(organization_id=org.id, username=name, password_hash="unused") for name in ("a", "b")]
            doc = IngestionDocument(organization_id=org.id, source_id=source.id,
                sha256="a"*64, filename="synthetic.xlsx", status="extracted")
            db.add_all([doc, *users]); db.flush()
            db.add_all([UserRole(user_id=user.id, role_id=role.id) for user in users])
            db.add_all([RolePermission(role_id=role.id, permission_id=permission.id) for permission in permissions])
            job = IngestionJob(organization_id=org.id, document_id=doc.id, status="extracted")
            batch = ClaimBatch(organization_id=org.id, ingestion_document_id=doc.id,
                created_by=users[0].id, source_sha256=doc.sha256)
            db.add_all([job, batch]); db.flush()
            record = ExtractedSourceRecord(job_id=job.id, locator={"row": 2}, values={})
            db.add(record); db.flush()
            claim = ClaimEntry(organization_id=org.id, batch_id=batch.id, extracted_record_id=record.id,
                source_locator={"row": 2}, source_values={}, claim_reference="SYN", beneficiary_token="SYN",
                provider_code="SYN", service_code="SYN", service_date=date(2026, 1, 1),
                claimed_amount=Decimal("1"), currency="USD")
            db.add(claim); db.flush()
            snapshots = [AuditSnapshot(organization_id=org.id, claim_id=claim.id,
                policy_id="synthetic", policy_fingerprint=fingerprint*64, calculation={}, findings={},
                verification={}, created_by=users[0].id, created_at=now_utc() + timedelta(days=index))
                for index, fingerprint in enumerate("bc")]
            db.add_all(snapshots); db.flush()
            previous = GovernanceCase(organization_id=org.id, claim_id=claim.id,
                audit_snapshot_id=snapshots[0].id, opened_by=users[0].id)
            db.add(previous); db.flush()
            db.add(GovernanceEvent(case_id=previous.id, organization_id=org.id, version=1,
                kind="request_reaudit", actor_id=users[0].id, snapshot_id=snapshots[0].id, payload={}))
            db.commit()
            yield isolated, users[0].id, users[1].id, previous.id, snapshots[1].id
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        engine.dispose()


@pytest.mark.parametrize("first,second", [("open", "open"), ("open", "link"), ("link", "open")])
def test_parallel_first_open_and_reaudit_have_one_case(scenario, first, second):
    engine, first_user, second_user, old_case, snapshot = scenario
    pending_insert, release_insert, second_started = Event(), Event(), Event()
    backend = {}

    def run(operation, user_id, leader=False):
        with Session(engine) as db:
            db.execute(text("SET LOCAL statement_timeout = '12s'"))
            if leader:
                @event.listens_for(db, "before_flush")
                def pause_first_insert(session, *_):
                    if any(isinstance(obj, GovernanceCase) for obj in session.new):
                        pending_insert.set()
                        assert release_insert.wait(10)
            else:
                backend["pid"] = db.scalar(text("SELECT pg_backend_pid()"))
                second_started.set()
            user = db.get(User, user_id)
            if operation == "open":
                return open_case(db, user, snapshot).id
            try:
                return append_event(db, user, old_case, "link_reaudit",
                    {"new_snapshot_id": snapshot}).payload["linked_case_id"]
            except GovernanceBlocked as exc:
                assert str(exc) == "re-audit snapshot already governed"
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(run, first, first_user, True)
        try:
            assert pending_insert.wait(5)
            b = pool.submit(run, second, second_user)
            assert second_started.wait(5)
            # Do not release the first writer until the second reaches the DB lock
            # or (on the old implementation) inserts a duplicate and finishes.
            deadline = monotonic() + 5
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                while not b.done() and monotonic() < deadline:
                    if observer.scalar(text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"),
                                       {"pid": backend["pid"]}):
                        break
                    sleep(.01)
                else:
                    assert b.done(), "second worker neither completed nor reached the contested lock"
        finally:
            release_insert.set()
        first_id, second_id = a.result(timeout=15), b.result(timeout=15)

    with Session(engine) as db:
        cases = db.scalars(select(GovernanceCase.id).where(GovernanceCase.audit_snapshot_id == snapshot)).all()
        assert cases == [first_id]
        assert second_id == (None if second == "link" else first_id)
        logs = db.scalars(select(AuditLog.action)).all()
        assert logs == ["g6_link_reaudit" if first == "link" else "g6_case_opened"]
        links = db.scalars(select(GovernanceEvent).where(GovernanceEvent.kind == "link_reaudit")).all()
        assert len(links) == int(first == "link")
        if links:
            assert links[0].payload["linked_case_id"] == first_id


def test_g6_creation_lock_can_be_acquired_in_postgres_read_only_transaction(scenario):
    from mcias.governance_g6 import _lock_case_creation

    engine, _, _, _, snapshot_id = scenario
    with Session(engine) as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        snapshot = db.get(AuditSnapshot, snapshot_id)
        assert snapshot is not None
        _lock_case_creation(db, snapshot)
        assert db.scalar(text(
            "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() "
            "AND locktype = 'advisory' AND granted"
        )) == 1
        db.rollback()

        assert db.scalar(text(
            "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() "
            "AND locktype = 'advisory' AND granted"
        )) == 0
