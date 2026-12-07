import os
import shutil
import uuid
from pathlib import Path

_run_id = uuid.uuid4().hex
_database_name = f"trustlens_test_{_run_id}.db"
_upload_dir = f"./test-uploads-{_run_id}"
os.environ["DATABASE_URL"] = f"sqlite:///{_database_name}"
os.environ["SECRET_KEY"] = "test-only-secret-key-not-for-production"
os.environ["UPLOAD_DIR"] = _upload_dir
os.environ["APP_ENVIRONMENT"] = "test"
os.environ["COOKIE_SECURE"] = "false"

import pytest
from fastapi.testclient import TestClient
from app.config import settings
from app.db import Base, engine
from app.main import app
from app.rate_limit import _events


@pytest.fixture(scope="session", autouse=True)
def database_schema():
    Base.metadata.create_all(bind=engine)
    yield
    engine.dispose()
    Path(_database_name).unlink(missing_ok=True)
    shutil.rmtree(_upload_dir, ignore_errors=True)


@pytest.fixture
def client(database_schema):
    _events.clear()
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def account(client):
    response = client.post("/api/v1/auth/register", json={"email": "person@example.com", "password": "a-long-test-password"})
    assert response.status_code == 201, response.text
    return response.json()
