import os

# Tests always run against a real, dedicated Postgres database -- never
# sqlite, never mocks. This must be set before `app.config` is imported by
# anything else in the process (conftest.py is collected first by pytest).
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg2://paywallet:paywallet_pw@localhost:5432/paywallet_test",
)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import models
from app.config import settings
from app.database import get_db
from app.main import app

engine = create_engine(settings.DATABASE_URL, future=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


@pytest.fixture()
def engine_url():
    return settings.DATABASE_URL


@pytest.fixture(autouse=True)
def clean_db():
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE ledger_entries, transfers, accounts RESTART IDENTITY CASCADE")
        )
    yield


@pytest.fixture()
def db_session():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def make_account(db_session):
    def _make(email, balance_cents=0, is_system=False, password_hash="x"):
        acc = models.Account(
            email=email,
            full_name=email.split("@")[0],
            hashed_password=password_hash,
            balance_cents=balance_cents,
            is_system=is_system,
        )
        db_session.add(acc)
        db_session.commit()
        db_session.refresh(acc)
        return acc

    return _make


@pytest.fixture()
def client():
    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
