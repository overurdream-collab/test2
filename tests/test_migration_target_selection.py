"""Offline-command regressions: reject ambiguous targets before a database connection."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEST_URL = "postgresql+psycopg://ci:synthetic_test_password@127.0.0.1/mcias_e2e"
RUNTIME_URL = "postgresql+psycopg://operator:synthetic_runtime_password@127.0.0.1/mcias"


def run_sql(tmp_path, env):
    environment = {k: v for k, v in os.environ.items() if not k.upper().startswith("MCIAS_")}
    environment.update(env)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "from alembic import command; from alembic.config import Config; "
            "import sys; cfg = Config(sys.argv[1] + '/alembic.ini'); "
            "cfg.set_main_option('script_location', sys.argv[1] + '/alembic'); "
            "command.upgrade(cfg, '0001_g1', sql=True)",
            str(ROOT),
        ],
        env={**environment, "PYTHONPATH": str(ROOT)},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("dotenv", [False, True])
def test_migration_rejects_test_override_in_production(tmp_path, dotenv):
    env = {"MCIAS_TEST_DATABASE_URL": TEST_URL}
    if dotenv:
        (tmp_path / ".env").write_text(
            f"MCIAS_ENVIRONMENT=production\nMCIAS_DATABASE_URL={RUNTIME_URL}\n"
        )
    else:
        env.update(MCIAS_ENVIRONMENT="production", MCIAS_DATABASE_URL=RUNTIME_URL)
    result = run_sql(tmp_path, env)
    assert result.returncode != 0
    assert "ALEMBIC_TEST_OVERRIDE_IN_PRODUCTION" in result.stderr
    assert "CREATE TABLE" not in result.stdout
    assert "synthetic_" not in result.stderr


def test_migration_rejects_different_runtime_and_test_targets(tmp_path):
    result = run_sql(
        tmp_path,
        {"MCIAS_DATABASE_URL": RUNTIME_URL, "MCIAS_TEST_DATABASE_URL": TEST_URL},
    )
    assert result.returncode != 0
    assert "ALEMBIC_AMBIGUOUS_DATABASE_TARGET" in result.stderr
    assert "CREATE TABLE" not in result.stdout
    assert "synthetic_" not in result.stderr


@pytest.mark.parametrize(
    "env",
    [
        {"MCIAS_TEST_DATABASE_URL": TEST_URL},
        {"MCIAS_DATABASE_URL": TEST_URL, "MCIAS_TEST_DATABASE_URL": TEST_URL},
        {"MCIAS_DATABASE_URL": RUNTIME_URL},
    ],
)
def test_migration_keeps_explicit_unambiguous_workflows(tmp_path, env):
    result = run_sql(tmp_path, env)
    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE" in result.stdout
