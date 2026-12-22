import json
import pytest
from fastapi.testclient import TestClient
from backend.app import profile_extract
from backend.app.db import init_db
from backend.app.main import app
from backend.app.profile_extract import grounded, ground_profile, regex_contacts
from backend.app.resume_parser import extract_text

RESUME = """Jane Doe
Backend & Applied AI Engineer
Austin, TX | jane.doe@example.com | +1 (555) 010-0100 | linkedin.com/in/janedoe | https://github.com/janedoe

Experience
Software Engineer, Example Co — Remote
Jun 2021 – Present
- Built REST APIs.
Data Analyst, Northwind
2018 - 2021

Education
BSc Computer Science, State University, 2018
"""

MODEL_OUTPUT = {
    "full_name": "Jane Doe",
    "headline": "Backend & Applied AI Engineer",
    "location": "Austin, TX",
    "education": ["BSc Computer Science, State University, 2018", "MSc Data Science, 2020"],
    "positions": [
        {"company": "Example Co", "title": "Software Engineer", "location": "Remote",
         "start_date": "Jun 2021", "end_date": "Present"},
        {"company": "Northwind", "title": "Senior Data Analyst",
         "start_date": "2018", "end_date": "2021"},
        {"company": "Initech", "title": "Intern", "start_date": "2017"},
    ],
}


def test_regex_contacts():
    contacts = regex_contacts(RESUME)
    assert contacts["email"] == "jane.doe@example.com"
    assert contacts["phone"] == "+1 (555) 010-0100"
    assert contacts["links"] == ["linkedin.com/in/janedoe", "https://github.com/janedoe"]


def test_date_ranges_are_not_phone_numbers():
    assert regex_contacts("Name\n2018 - 2021\n")["phone"] == ""


def test_grounded_accepts_dash_variants_and_rejects_new_words():
    assert grounded("Jun 2021 - Present", RESUME)
    assert grounded("Example Co", RESUME)
    assert not grounded("Senior Data Analyst", RESUME)
    assert not grounded("Initech", RESUME)


def test_ground_profile_drops_values_absent_from_resume():
    result = ground_profile(json.loads(json.dumps(MODEL_OUTPUT)), RESUME)
    profile = result["profile"]
    assert profile["full_name"] == "Jane Doe"
    assert profile["education"] == "BSc Computer Science, State University, 2018"
    titles = [(p["company"], p["title"]) for p in result["positions"]]
    assert titles == [("Example Co", "Software Engineer")]
    assert result["positions"][0]["start_date"] == "Jun 2021"
    dropped = " ".join(result["dropped"])
    assert "MSc Data Science" in dropped
    assert "Senior Data Analyst" in dropped and "Initech" in dropped


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend.app import config
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "test.sqlite3"))
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def test_extract_endpoint_requires_resume_and_saves_nothing(client, monkeypatch):
    assert client.post("/resume/extract-profile").status_code == 400
    monkeypatch.setattr(profile_extract, "generate",
                        lambda prompt, json_mode=False, model=None: json.dumps(MODEL_OUTPUT))
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    response = client.post("/resume/extract-profile")
    assert response.status_code == 200
    assert response.json()["profile"]["email"] == "jane.doe@example.com"
    assert client.get("/profile").json()["full_name"] == ""
    assert client.get("/positions").json() == []


def test_import_fills_only_empty_fields_and_skips_existing_positions(client):
    client.put("/profile", json={"full_name": "Jane Q. Doe"})
    client.post("/positions", json={"company": "Example Co", "title": "software engineer"})
    response = client.post("/profile/import", json={
        "profile": {"full_name": "Jane Doe", "email": "jane.doe@example.com"},
        "positions": [
            {"company": "Example Co", "title": "Software Engineer"},
            {"company": "Northwind", "title": "Data Analyst", "sort_order": 1},
        ],
    })
    assert response.status_code == 200
    body = response.json()
    assert body["profile"]["full_name"] == "Jane Q. Doe"
    assert body["profile"]["email"] == "jane.doe@example.com"
    assert body["positions_added"] == 1
    assert len(body["positions"]) == 2


def test_docx_paragraphs_are_joined_with_real_newlines():
    import io
    from docx import Document
    doc = Document()
    doc.add_paragraph("First line")
    doc.add_paragraph("Second line")
    buffer = io.BytesIO()
    doc.save(buffer)
    assert extract_text("r.docx", buffer.getvalue()) == "First line\nSecond line"
