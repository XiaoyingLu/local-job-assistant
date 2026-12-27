"""Fixtures for tests of the HTTP API. A test file with a fixture of the same name uses its own."""
import pytest
from fastapi.testclient import TestClient
from backend.app import config
from backend.app.main import app
from tests.example_job import JOB


@pytest.fixture
def database(tmp_path, monkeypatch):
    """The path of an empty database, which is made when the app starts."""
    path = tmp_path / "t.sqlite3"
    monkeypatch.setattr(config.settings, "database_path", str(path))
    return path


@pytest.fixture
def client(database):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def job_id(client):
    return client.post("/jobs", json=JOB).json()["id"]
