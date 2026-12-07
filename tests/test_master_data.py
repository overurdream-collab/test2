"""Synthetic API and database regressions for the non-authoritative master registry."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from mcias.app import app, get_db
from mcias.models import AuditLog, Base, Organization, Permission, Role, RolePermission, SessionToken, SourceFile, User, UserRole
from mcias.models_ingestion import IngestionDocument
from mcias.models_master_data import CoverageRecord
from mcias.security import hash_password

PATH = "/api/v1/reference/master-data"
START = "2025-01-01"
END = "2025-04-01"
HASH = "c" * 64
BLOCKED_HASH = "d" * 64
MISMATCH_HASH = "e" * 64
PASSWORD = "SYNTHETIC fixture password 92!"


@pytest.fixture
def registry():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        org, other = Organization(name="SYN Alpha"), Organization(name="SYN Beta")
        read, write, legacy_read = [Permission(code=p) for p in ("master_data.read", "master_data.write", "reference.read")]
        roles = [Role(code=f"SYN-{kind}") for kind in ("editor", "reader", "legacy")]
        profile = Permission(code="profile.read")
        db.add_all([org, other, read, write, legacy_read, profile, *roles])
        db.flush()
        db.add_all(RolePermission(role_id=role.id, permission_id=grant.id)
                   for role, grants in zip(roles, ((read, write, profile), (read, profile), (legacy_read, profile)))
                   for grant in grants)
        fixture_hash = hash_password(PASSWORD)
        for label, tenant, role in (("editor", org, roles[0]), ("reader", org, roles[1]),
                                    ("legacy", org, roles[2]), ("foreign", other, roles[0])):
            user = User(username=label, organization_id=tenant.id, password_hash=fixture_hash)
            db.add(user)
            db.flush()
            db.add_all([UserRole(user_id=user.id, role_id=role.id),
                        SessionToken(user_id=user.id, token_hash=sha256(label.encode()).hexdigest(),
                                     expires_at=datetime.now(timezone.utc) + timedelta(hours=1))])
        for tenant, digest, status, original_digest in (
            (org, HASH, "extracted", HASH), (org, BLOCKED_HASH, "review_required", BLOCKED_HASH),
            (org, MISMATCH_HASH, "extracted", "9" * 64), (other, "f" * 64, "extracted", "f" * 64),
        ):
            source = SourceFile(sha256=original_digest, original_filename="synthetic.csv", storage_key=tenant.id + digest)
            db.add(source)
            db.flush()
            db.add(IngestionDocument(organization_id=tenant.id, sha256=digest, filename=source.original_filename,
                                     status=status, source_id=source.id))
        db.commit()
        organization_id = org.id

    def dependency():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = dependency
    try:
        with TestClient(app) as client:
            yield client, engine, organization_id
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def _headers(role="editor"):
    return {"Authorization": "Bearer " + role}


def _create(client, entity, role="editor", **fields):
    response = client.post(f"{PATH}/{entity}", headers=_headers(role), json=fields)
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def _coverage(beneficiary_id, insurer_id, **overrides):
    return dict(dict(beneficiary_id=beneficiary_id, insurer_id=insurer_id, evidence_sha256=HASH,
                     effective_from=START, effective_until=END, contract_number="SYN CONTRACT"), **overrides)


def test_real_http_capability_gates_and_directory_cas(registry):
    client, engine, org_id = registry
    target = f"{PATH}/insurers"
    assert client.get(target).status_code == 401
    assert client.get(target, headers=_headers("legacy")).status_code == 403
    payload = {"code": "SYN-1", "display_name": "شركة اصطناعية"}
    assert client.post(target, headers=_headers("reader"), json=payload).status_code == 403
    insurer = _create(client, "insurers", **payload)
    provider = _create(client, "providers", code="SYN-P1", display_name="Synthetic", kind="laboratory")
    assert provider["kind"] == "laboratory"
    assert client.post(target, headers=_headers(), json=payload).status_code == 409
    other = _create(client, "insurers", "foreign", **payload)
    assert other["id"] != insurer["id"]
    assert client.get(f"{target}/{other['id']}", headers=_headers()).status_code == 404
    result = client.patch(f"{target}/{insurer['id']}", headers=_headers(),
                          json={"expected_version": 1, "display_name": "Updated Synthetic"})
    assert result.status_code == 200 and result.json()["version"] == 2
    assert result.json()["display_name"] == "Updated Synthetic"
    assert client.patch(f"{target}/{insurer['id']}", headers=_headers(),
                        json={"expected_version": 1, "display_name": "Stale"}).status_code == 409
    malicious = client.post(target, headers=_headers(), json={**payload, "organization_id": "SYN-PRIVATE"})
    assert malicious.status_code == 422 and "SYN-PRIVATE" not in malicious.text
    with Session(engine) as db:
        events = db.scalars(select(AuditLog).where(AuditLog.resource_id == insurer["id"])).all()
        assert {entry.action for entry in events} == {"master_data.created", "master_data.renamed"}
        assert all(entry.details["organization_id"] == org_id and "شركة" not in str(entry.details) for entry in events)


def test_temporal_registry_preserves_overlap_and_history(registry):
    client, _, _ = registry
    person = _create(client, "beneficiaries", token="SYN-MEMBER-1")
    family = _create(client, "families", code="SYN-FAMILY-1")
    insurer = _create(client, "insurers", code="SYN-INS", display_name="Synthetic")
    membership = _create(client, "memberships", beneficiary_id=person["id"], family_id=family["id"],
                         effective_from=START, effective_until=END, evidence_sha256=HASH)
    first = _create(client, "coverage", **_coverage(person["id"], insurer["id"]))
    second = _create(client, "coverage", **_coverage(person["id"], insurer["id"], contract_number="SYN-OTHER"))
    assert client.post(f"{PATH}/coverage", headers=_headers(),
                       json=_coverage(person["id"], insurer["id"])).status_code == 409
    assert first["authority"] == membership["authority"] == "recorded_only"
    assert "eligible" not in first

    def items(kind, **filters):
        response = client.get(f"{PATH}/{kind}", headers=_headers("reader"),
                              params={"beneficiary_id": person["id"], **filters})
        assert response.status_code == 200
        return response.json()

    query = items("coverage", at=START, limit=1)
    assert len(query["items"]) == 1 and query["next_cursor"]
    page2 = items("coverage", at=START, after=query["next_cursor"], limit=1)
    assert {query["items"][0]["id"], page2["items"][0]["id"]} == {first["id"], second["id"]}
    assert items("coverage", at=END)["items"] == []
    assert len(items("memberships", at=START)["items"]) == 1
    url = f"{PATH}/coverage/{first['id']}/withdraw"
    assert client.post(url, headers=_headers("reader"), json={"reason": "source_corrected"}).status_code == 403
    withdrawal = client.post(url, headers=_headers(), json={"reason": "source_corrected"})
    assert withdrawal.status_code == 200 and withdrawal.json()["withdrawn_at"]
    assert client.post(url, headers=_headers(), json={"reason": "source_corrected"}).status_code == 409
    assert [record["id"] for record in items("coverage", at=START)["items"]] == [second["id"]]
    assert len(items("coverage")["items"]) == 2


def test_invalid_cross_tenant_or_inconsistent_evidence_fails_closed(registry):
    from datetime import date

    client, engine, org_id = registry
    person = _create(client, "beneficiaries", token="SYN-MEMBER-1")
    insurer = _create(client, "insurers", code="SYN-INS", display_name="Synthetic")
    foreign = _create(client, "insurers", "foreign", code="SYN-INS", display_name="Synthetic")
    target = f"{PATH}/coverage"
    assert client.post(target, headers=_headers(), json=_coverage(person["id"], foreign["id"])).status_code == 404
    for digest in (BLOCKED_HASH, MISMATCH_HASH, "f" * 64):
        assert client.post(target, headers=_headers(),
                           json=_coverage(person["id"], insurer["id"], evidence_sha256=digest)).status_code == 404
    assert client.post(target, headers=_headers(),
                       json=_coverage(person["id"], insurer["id"], effective_until=START)).status_code == 422
    with Session(engine) as db:
        db.add(CoverageRecord(organization_id=org_id, insurer_id=foreign["id"],
                              beneficiary_id=person["id"], evidence_sha256=HASH, contract_number="SYN",
                              effective_from=date.fromisoformat(START), effective_until=date.fromisoformat(END)))
        with pytest.raises(IntegrityError):
            db.commit()


def test_postgres_migration_and_database_tenant_boundary():
    import os
    from datetime import date
    from alembic import command
    from alembic.config import Config
    from mcias.models_master_data import Insurer, Beneficiary

    database_url = os.getenv("MCIAS_TEST_DATABASE_URL")
    if not database_url or not database_url.startswith("postgresql"):
        pytest.skip("requires the isolated MCIAS PostgreSQL test database")
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            assert set(db.scalars(select(Permission.code).where(
                Permission.code.in_(("master_data.read", "master_data.write"))))) == {
                "master_data.read", "master_data.write"
            }
            assert not list(db.scalars(select(RolePermission).join(Permission).where(
                Permission.code.in_(("master_data.read", "master_data.write")))))
            left, right = Organization(name="SYN-left"), Organization(name="SYN-right")
            db.add_all([left, right])
            db.flush()
            insurer = Insurer(organization_id=right.id, code="SYN-B", display_name="Synthetic")
            beneficiary = Beneficiary(organization_id=left.id, token="SYN-TOKEN")
            original = SourceFile(sha256=HASH, original_filename="synthetic.csv", storage_key=left.id)
            db.add_all([insurer, beneficiary, original])
            db.flush()
            db.add(IngestionDocument(organization_id=left.id, source_id=original.id,
                                     sha256=HASH, filename="synthetic.csv", status="extracted"))
            db.flush()
            coverage = CoverageRecord(organization_id=left.id, insurer_id=insurer.id,
                                      beneficiary_id=beneficiary.id, evidence_sha256=HASH,
                                      contract_number="SYN", effective_from=date.fromisoformat(START),
                                      effective_until=date.fromisoformat(END))
            db.add(coverage)
            with pytest.raises(IntegrityError, match="fk_master_coverage_directory"):
                db.flush()
            db.rollback()
    finally:
        engine.dispose()


def test_exact_search_does_not_disclose_foreign_records(registry):
    client, _, _ = registry
    local = _create(client, "beneficiaries", token="SYN-LOCAL")
    _create(client, "beneficiaries", "foreign", token="SYN-FOREIGN")
    target = f"{PATH}/beneficiaries/search"
    result = client.post(target, json={"code": "SYN-LOCAL"}, headers=_headers("reader"))
    assert result.status_code == 200 and [item["id"] for item in result.json()["items"]] == [local["id"]]
    assert client.post(target, json={"code": "SYN"}, headers=_headers("reader")).json()["items"] == []
    assert client.post(target, json={"code": "SYN-FOREIGN"}, headers=_headers()).json()["items"] == []
    assert client.post(target, json={"code": "SYN-LOCAL"}, headers=_headers("legacy")).status_code == 403


def test_actual_browser_master_data_roundtrip(registry):
    import os
    import socket
    import threading
    import time
    import uvicorn

    chromium = os.getenv("MCIAS_MASTER_DATA_CHROMIUM")
    if not chromium:
        pytest.skip("set MCIAS_MASTER_DATA_CHROMIUM to enable the loopback browser test")
    from playwright.sync_api import expect, sync_playwright

    client, _, _ = registry
    _create(client, "insurers", "foreign", code="SYN-NOT-LOCAL", display_name="Foreign fixture")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, lifespan="off"))
    runner = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    runner.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.025)
        assert server.started
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chromium, args=["--no-sandbox", "--disable-background-networking"])
            browser_context = browser.new_context(service_workers="block", timezone_id="UTC", viewport={"width": 1280, "height": 1000})
            blocked, errors, requests = [], [], []

            def local_only(route):
                url = route.request.url
                requests.append(url)
                if not url.startswith(origin + "/"):
                    blocked.append(url)
                    return route.abort()
                return route.continue_()

            browser_context.route("**/*", local_only)
            page = browser_context.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def login(username):
                page.goto(origin + "/institution/master-data")
                page.locator('[name="username"]').fill(username)
                page.locator('[name="password"]').fill(PASSWORD)
                page.locator("#login-form button[type=submit]").click()

            login("editor")
            expect(page.get_by_role("heading", name="السجلات المرجعية للمؤسسة")).to_be_visible()
            expect(page.locator("html")).to_have_attribute("dir", "rtl")
            page.get_by_role("button", name="EN", exact=True).click()
            expect(page.locator("html")).to_have_attribute("dir", "ltr")
            expect(page.get_by_role("heading", name="Institution master data")).to_be_visible()

            def click(label):
                page.get_by_role("button", name=label, exact=True).click()

            def save(**fields):
                form = page.locator("form").filter(has=page.get_by_role("button", name="Save record", exact=True))
                for key, value in fields.items():
                    target = form.locator(f'[name="{key}"]')
                    if key == "kind":
                        target.select_option(value)
                    else:
                        target.fill(value)
                click("Save record")

            save(code="SYN-BROWSER-INS", display_name="Synthetic insurance")
            row = page.locator("tbody tr").filter(has_text="SYN-BROWSER-INS")
            expect(row).to_be_visible()
            insurer_id = row.locator(".table-id").inner_text()
            click("Rename organization")
            page.locator('form:has(button:has-text("Save name")) [name="display_name"]').fill("Synthetic renamed")
            click("Save name")
            expect(row).to_contain_text("Synthetic renamed")
            assert "SYN-NOT-LOCAL" not in page.locator("main").inner_text()

            click("Providers")
            save(code="SYN-BROWSER-PROVIDER", display_name="Synthetic lab", kind="laboratory")
            expect(page.locator("tbody tr")).to_contain_text("Laboratory")
            click("Beneficiaries")
            save(token="SYN-BROWSER-PERSON")
            row = page.locator("tbody tr").filter(has_text="SYN-BROWSER-PERSON")
            expect(row).to_be_visible()
            person_id = row.locator(".table-id").inner_text()
            search = page.locator('form:has(button:has-text("Search exact code")) [name="token"]')
            search.fill("SYN-NONEXISTENT")
            click("Search exact code")
            expect(page.get_by_role("heading", name="No matching records")).to_be_visible()
            search.fill("SYN-BROWSER-PERSON")
            click("Search exact code")
            expect(row).to_be_visible()
            assert all("SYN-BROWSER-PERSON" not in url for url in requests)
            click("Families")
            save(code="SYN-BROWSER-FAMILY")
            row = page.locator("tbody tr").filter(has_text="SYN-BROWSER-FAMILY")
            expect(row).to_be_visible()
            family_id = row.locator(".table-id").inner_text()
            click("Family memberships")
            dates = {"effective_from": START, "effective_until": END, "evidence_sha256": HASH}
            save(beneficiary_id=person_id, family_id=family_id, **dates)
            expect(page.locator("tbody tr")).to_contain_text(family_id)
            click("Coverage records")
            save(beneficiary_id=person_id, insurer_id=insurer_id, contract_number="SYN-BROWSER-AGREEMENT", **dates)
            expect(page.locator("tbody tr")).to_contain_text("SYN-BROWSER-AGREEMENT")
            page.locator('form [name="at"]').fill(END)
            click("Filter")
            expect(page.get_by_role("heading", name="No matching records")).to_be_visible()
            click("Clear search")
            click("Withdraw record")
            page.locator('form [name="reason"]').select_option("source_corrected")
            click("Confirm withdrawal")
            expect(page.locator("tbody tr")).to_contain_text("SYN-BROWSER-AGREEMENT")
            expect(page.get_by_role("button", name="Withdraw record", exact=True)).to_have_count(0)
            click("Sign out")
            expect(page.locator("#login-form")).to_be_visible()
            assert "SYN-BROWSER-AGREEMENT" not in page.locator("body").inner_text()
            assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")

            login("reader")
            expect(page.get_by_role("heading", name="السجلات المرجعية للمؤسسة")).to_be_visible()
            expect(page.get_by_role("button", name="حفظ السجل", exact=True)).to_have_count(0)
            login("legacy")
            expect(page.get_by_role("heading", name="وصول غير مصرح")).to_be_visible()
            assert "SYN-BROWSER-INS" not in page.locator("body").inner_text()
            assert not blocked and not errors
            browser.close()
    finally:
        server.should_exit = True
        runner.join(timeout=5)
        listener.close()
