import threading

from fastapi.testclient import TestClient

from app.agent.extract import ExtractionError
from app.web.main import MAX_NOTES_CHARS, create_app
from tests.fakes import fake_assessment, with_recommendation

HEALTHY = lambda: {"database": True, "ollama": True}


def client(assess, tmp_path=None, **options):
    return TestClient(create_app(assess, checks=HEALTHY, **options))


# Original page


def test_form_page_loads():
    page = client(lambda notes: None).get("/")
    assert page.status_code == 200 and "Client notes" in page.text and "Notes are not stored" in page.text


def test_submitting_notes_shows_the_report_as_html():
    seen = []

    def assess(notes):
        seen.append(notes)
        return with_recommendation(fake_assessment())

    page = client(assess).post("/", data={"notes": "Managers approve orders."})
    assert page.status_code == 200 and seen == ["Managers approve orders."]
    assert "<h1>Draft recommendation</h1>" in page.text and "<table>" in page.text
    assert "Test Plan 2" in page.text and "Managers approve orders." in page.text


def test_html_from_notes_or_report_cannot_run():
    report_text = '<script>alert(1)</script> [x](javascript:alert(1))'
    page = client(lambda notes: fake_assessment(report_text)).post(
        "/", data={"notes": "<img src=x onerror=alert(1)>"})
    assert "<script>" not in page.text and "<img src=x" not in page.text
    assert 'href="javascript:' not in page.text


def test_empty_and_oversized_notes_are_refused_without_running():
    calls = []
    app = client(lambda notes: calls.append(notes))
    assert app.post("/", data={"notes": "   "}).status_code == 400
    assert app.post("/", data={"notes": "x" * (MAX_NOTES_CHARS + 1)}).status_code == 400
    assert app.post("/api/drafts", json={"notes": ""}).status_code == 400
    assert app.post("/api/drafts", json={"notes": "x" * (MAX_NOTES_CHARS + 1)}).status_code == 400
    assert calls == []


def test_model_failure_shows_a_clear_error():
    def assess(notes):
        raise ExtractionError("the model's output was invalid")

    app = client(assess)
    assert app.post("/", data={"notes": "notes"}).status_code == 502
    response = app.post("/api/drafts", json={"notes": "notes"})
    assert response.status_code == 502 and "Check that Ollama is running" in response.json()["detail"]


def test_only_one_draft_runs_at_a_time():
    started, release = threading.Event(), threading.Event()

    def slow(notes):
        started.set()
        release.wait(5)
        return fake_assessment()

    app = client(slow)
    first = threading.Thread(target=lambda: app.post("/api/drafts", json={"notes": "first"}))
    first.start()
    started.wait(5)
    try:
        assert app.post("/api/drafts", json={"notes": "second"}).status_code == 503
        assert app.post("/", data={"notes": "second"}).status_code == 503
    finally:
        release.set()
        first.join()


# JSON API


def test_api_returns_the_assessment_as_structured_json():
    data = client(lambda notes: with_recommendation(fake_assessment())).post(
        "/api/drafts", json={"notes": "Managers approve orders."}).json()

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
    assert data["data_version"]["plan_facts"] == 2


def test_api_health_and_stats(engine):
    app = client(lambda notes: None, engine=engine)
    assert app.get("/api/health").json()["status"] == "ok"
    stats = app.get("/api/stats").json()
    assert stats["count"] == 0 and stats["recent"] == []


def test_built_frontend_is_served_under_app(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    app = client(lambda notes: None, frontend_dist=tmp_path)
    page = app.get("/app/")
    assert page.status_code == 200 and "id=root" in page.text


def test_missing_frontend_build_is_not_mounted(tmp_path):
    assert client(lambda notes: None, frontend_dist=tmp_path).get("/app/").status_code == 404
