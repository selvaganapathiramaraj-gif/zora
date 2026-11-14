import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import auth
from app.agent.extract import ExtractionError
from app.db.models import Base
from app.web.main import MAX_NOTES_CHARS, REQUEST_HEADER, create_app
from tests.fakes import fake_assessment, with_recommendation

HEADERS = {REQUEST_HEADER: "1"}
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    auth.create_user(engine, "tester", "Test User", PASSWORD)
    yield
    truncate()


def client(engine, assess, **options):
    app = TestClient(create_app(lambda notes, user_id=None, as_notes=False, as_question=False: assess(notes), checks=lambda: {"database": True},
                                engine=engine, **options))
    assert app.post("/api/login", json={"username": "tester", "password": PASSWORD}, headers=HEADERS).status_code == 200
    return app


def draft(app, notes):
    return app.post("/api/drafts", json={"notes": notes}, headers=HEADERS)


def test_api_returns_the_assessment_as_structured_json(engine):
    data = draft(client(engine, lambda notes: with_recommendation(fake_assessment())), "Managers approve orders.").json()

    assert data["requirements"][0] == {
        "number": 1, "text": "Managers approve sales orders", "quote": "approve", "quote_found": True,
        "kind": "explicit", "mandatory": True, "quantity": None, "quantity_unit": None,
        "features": [{"product": "Zoho Books", "feature": "Approvals"}],
    }
    [product] = data["products"]
    assert product["recommended"] == "Test Plan 2" and product["recommended_outcome"] == "pass"
    assert [p["outcome"] for p in product["plans"]] == ["fail", "pass"]
    assert product["plans"][1]["checks"][0]["verified_at"] == "2026-11-01"
    assert data["notices"] == [{"code": "quote_not_found", "message": "Requirement 1 quote not found.",
                                "requirement": 1, "severity": "medium"}]
    assert data["evidence"][0]["results"][0]["example_amounts"] is True
    assert "content" not in data["evidence"][0]["results"][0]


def test_empty_and_oversized_notes_are_refused_without_running(engine):
    calls = []
    app = client(engine, lambda notes: calls.append(notes))
    assert draft(app, "   ").status_code == 400
    assert draft(app, "x" * (MAX_NOTES_CHARS + 1)).status_code == 400
    assert calls == []


def test_model_failure_gives_a_clear_error(engine):
    def assess(notes):
        raise ExtractionError("the model's output was invalid")

    response = draft(client(engine, assess), "notes")
    assert response.status_code == 502 and "Check that Ollama is running" in response.json()["detail"]


def test_only_one_draft_runs_at_a_time(engine):
    started, release = threading.Event(), threading.Event()

    def slow(notes):
        started.set()
        release.wait(5)
        return fake_assessment()

    app = client(engine, slow)
    first = threading.Thread(target=lambda: draft(app, "first"))
    first.start()
    started.wait(5)
    try:
        assert draft(app, "second").status_code == 503
    finally:
        release.set()
        first.join()


def test_api_stats_and_security_headers(engine):
    app = client(engine, lambda notes: None)
    response = app.get("/api/stats")
    assert response.json()["count"] == 0 and response.json()["recent"] == []
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-frame-options"] == "DENY"


def test_built_frontend_is_served_under_app(engine, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    page = client(engine, lambda notes: None, frontend_dist=tmp_path).get("/app/")
    assert page.status_code == 200 and "id=root" in page.text


def test_missing_frontend_build_is_not_mounted(engine, tmp_path):
    assert client(engine, lambda notes: None, frontend_dist=tmp_path).get("/app/").status_code == 404


def test_the_choice_to_send_text_as_notes_or_a_question_reaches_the_agent(engine):
    seen = []
    app = TestClient(create_app(
        lambda notes, user_id=None, as_notes=False, as_question=False: seen.append((as_notes, as_question))
        or fake_assessment(),
        checks=lambda: {"database": True}, engine=engine))
    app.post("/api/login", json={"username": "tester", "password": PASSWORD}, headers=HEADERS)
    app.post("/api/drafts", json={"notes": "notes"}, headers=HEADERS)
    app.post("/api/drafts", json={"notes": "notes", "as_notes": True}, headers=HEADERS)
    app.post("/api/drafts", json={"notes": "notes", "as_question": True}, headers=HEADERS)
    assert seen == [(False, False), (True, False), (False, True)]
