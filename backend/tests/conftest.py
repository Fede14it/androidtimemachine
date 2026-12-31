"""Tests run against real PostgreSQL, Valkey and restic: there are no mocks of the storage layer.

ATM_TEST_DATABASE_URL must allow CREATE DATABASE; every run uses its own database.
"""

import os
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ADMIN_URL = os.environ.get("ATM_TEST_DATABASE_URL", "postgresql+psycopg://atm:atm@127.0.0.1:55432/atm")
DB_NAME = f"atm_test_{uuid.uuid4().hex[:10]}"
DATA = Path(tempfile.mkdtemp(prefix="atm-test-"))
W = os.environ.get("PYTEST_XDIST_WORKER", "master")  # One Redis database per process.
BACKEND = Path(__file__).parent.parent

os.environ |= {
    "ATM_DATABASE_URL": make_url(ADMIN_URL).set(database=DB_NAME).render_as_string(hide_password=False),
    "ATM_REDIS_URL": os.environ.get(
        "ATM_TEST_REDIS_URL", f"redis://127.0.0.1:56379/{9 if W == 'master' else 1 + int(W[2:]) % 8}"
    ),
    "ATM_SECRET_KEY": "test-secret-key-test-secret-key-0000",
    "ATM_MASTER_KEY": "test-master-key-test-master-key-0000",
    "ATM_DATA_DIR": str(DATA),
    "ATM_COOKIE_SECURE": "false",
    "ATM_PUBLIC_URL": "http://testserver",
    "ATM_MIN_FREE_BYTES": "0",
    "ATM_GITHUB_REPOSITORY": "",
    "ATM_LOGIN_ATTEMPTS_PER_MINUTE": "5",
}
sys.path[:0] = [str(BACKEND.parent / "scripts"), str(BACKEND.parent / "virtualization")]


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    from alembic.config import Config

    from alembic import command
    from atm.db import get_engine

    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {DB_NAME}"))
    command.upgrade(Config(BACKEND / "alembic.ini"), "head")
    yield
    get_engine().dispose()
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE {DB_NAME} WITH (FORCE)"))


@pytest.fixture(autouse=True)
def clean_redis() -> None:
    from atm.events import get_redis

    get_redis().flushdb()
