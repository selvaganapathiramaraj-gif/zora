"""The web app: a JSON API for the React front end, plus the original simple page.

Run: .venv/bin/uvicorn app.web.main:app --host 127.0.0.1 --port 8000

  /app/            React front end (built from ../frontend into frontend/dist)
  /api/drafts      POST {"notes": "..."} -> the assessment as JSON
  /api/stats       recent runs, counts and codes only
  /api/health      database, Ollama and both models
  /                the original server-rendered page (kept until /app replaces it)

Local use only. Notes are used for one request and not stored or logged;
each draft is recorded in agent_runs as counts and codes only (see
app.agent.observe). One draft runs at a time, because the local model needs
most of the machine's memory.
"""

import html
import logging
import threading
from collections.abc import Callable
from pathlib import Path

import httpx
from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.agent import observe, report, serialize
from app.agent.extract import ExtractionError
from app.agent.llm import LLMError, OllamaLLM
from app.agent.pipeline import Assessment
from app.config import settings
from app.retrieval.embeddings import EmbeddingError, OllamaEmbedder
from app.web import stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per Ollama call is noise

MAX_NOTES_CHARS = 20_000
FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
# Raw HTML in the report is shown as text, so nothing from the notes or the
# model can run in the page. Unsafe links (javascript: and similar) are refused.
_MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table")
ENGINE = create_engine(settings.database_url, pool_pre_ping=True)
AGENT_ERRORS = (ExtractionError, LLMError, EmbeddingError)


def real_assessment(notes: str) -> Assessment:
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    return observe.run_and_record(ENGINE, llm, embedder, notes)


def real_checks(engine: Engine = ENGINE) -> dict:
    """Is everything a draft needs available? Database, Ollama, and both models."""
    result = {"database": False, "ollama": False, "llm_model": False, "embedding_model": False}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        result["database"] = True
    except Exception:
        pass
    try:
        response = httpx.get(f"{settings.ollama_url.rstrip('/')}/api/tags", timeout=5)
        response.raise_for_status()
        names = {m["name"] for m in response.json().get("models", [])}
        names |= {n.removesuffix(":latest") for n in names}
        result["ollama"] = True
        result["llm_model"] = settings.llm_model in names
        result["embedding_model"] = settings.embedding_model in names
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    return result


class DraftRequest(BaseModel):
    notes: str


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ZORA recommendations</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; max-width: 960px; margin: 2rem auto;
         padding: 0 1rem; color: #1f2328; line-height: 1.5; }}
  nav {{ font-size: .9rem; margin-bottom: 1rem; }}
  nav a {{ margin-right: 1rem; }}
  textarea {{ width: 100%; min-height: 14rem; font: inherit; padding: .6rem; box-sizing: border-box; }}
  button {{ font: inherit; padding: .5rem 1.2rem; margin-top: .6rem; cursor: pointer; }}
  .note {{ color: #57606a; font-size: .9rem; }}
  .error {{ background: #ffebe9; border: 1px solid #ff8182; padding: .7rem 1rem; border-radius: 6px; }}
  .report {{ border-top: 2px solid #d0d7de; margin-top: 2rem; padding-top: 1rem; }}
  table {{ border-collapse: collapse; width: 100%; font-size: .92rem; margin-bottom: 1rem; }}
  th, td {{ border: 1px solid #d0d7de; padding: .3rem .5rem; text-align: left; vertical-align: top; }}
  .report blockquote {{ background: #fff8c5; margin: 0; padding: .5rem 1rem; border-left: 4px solid #d4a72c; }}
  .tiles {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: .6rem; margin: 1rem 0; }}
  .tile {{ border: 1px solid #d0d7de; border-radius: 6px; padding: .6rem .8rem; }}
  .tile .label {{ color: #57606a; font-size: .8rem; }}
  .tile .value {{ font-size: 1.3rem; font-weight: 600; }}
</style></head>
<body>
<nav><a href="/">New draft</a><a href="/stats">Stats</a><a href="/app/">New app</a></nav>
{body}
</body></html>"""

FORM = """<h1>ZORA: Zoho product recommendations</h1>
<p class="note">Zoho Books, Zoho Billing and Zoho Procurement, India. Use anonymised notes only.
The result is a draft for consultant review. Notes are not stored.</p>
<form method="post" action="/" onsubmit="this.querySelector('button').disabled=true;
  this.querySelector('button').textContent='Working... (about a minute)'">
<label for="notes"><strong>Client notes</strong></label>
<textarea id="notes" name="notes" maxlength="{max_chars}" required>{notes}</textarea>
<button type="submit">Create draft</button>
</form>
{error}
{report}"""


def render_page(notes: str = "", report_markdown: str | None = None, error: str | None = None) -> str:
    body = FORM.format(
        max_chars=MAX_NOTES_CHARS,
        notes=html.escape(notes),
        error=f'<p class="error">{html.escape(error)}</p>' if error else "",
        report=f'<div class="report">{_MARKDOWN.render(report_markdown)}</div>' if report_markdown else "",
    )
    return PAGE.format(body=body)


def _problem(notes: str) -> tuple[int, str] | None:
    if not notes.strip():
        return 400, "Please paste the client notes."
    if len(notes) > MAX_NOTES_CHARS:
        return 400, f"The notes are too long ({len(notes):,} characters; the limit is {MAX_NOTES_CHARS:,})."
    return None


def create_app(
    assess: Callable[[str], Assessment] = real_assessment,
    checks: Callable[[], dict] = real_checks,
    engine: Engine = ENGINE,
    frontend_dist: Path = FRONTEND_DIST,
) -> FastAPI:
    app = FastAPI(title="ZORA", docs_url=None, redoc_url=None, openapi_url=None)
    busy = threading.Lock()

    def run_draft(notes: str) -> tuple[int, Assessment | str]:
        """(status, assessment) or (status, message). Shared by the page and the API."""
        problem = _problem(notes)
        if problem:
            return problem
        if not busy.acquire(blocking=False):
            return 503, "Another draft is being created. Please try again in a minute."
        try:
            return 200, assess(notes)
        except AGENT_ERRORS as exc:
            return 502, f"The draft could not be created: {exc}. Check that Ollama is running, then try again."
        finally:
            busy.release()

    @app.post("/api/drafts")
    def create_draft(request: DraftRequest) -> JSONResponse:
        status, result = run_draft(request.notes)
        if status != 200:
            return JSONResponse({"detail": result}, status_code=status)
        return JSONResponse(serialize.to_dict(result))

    @app.get("/api/stats")
    def stats_json() -> dict:
        return stats.to_json(stats.collect(engine))

    def health_response() -> JSONResponse:
        result = checks()
        ok = all(result.values())
        return JSONResponse({"status": "ok" if ok else "degraded", **result}, status_code=200 if ok else 503)

    app.get("/api/health")(health_response)
    app.get("/health")(health_response)

    @app.get("/", response_class=HTMLResponse)
    def form() -> str:
        return render_page()

    @app.post("/", response_class=HTMLResponse)
    def create(notes: str = Form("")) -> HTMLResponse:
        status, result = run_draft(notes)
        if status != 200:
            shown = notes[:MAX_NOTES_CHARS]
            return HTMLResponse(render_page(shown, error=result), status_code=status)
        steps = ", ".join(f"{name} {seconds:.0f}s" for name, seconds in result.timings.items())
        markdown = report.render(result) + f"\nTime taken: {steps}.\n"
        return HTMLResponse(render_page(notes, report_markdown=markdown))

    @app.get("/stats", response_class=HTMLResponse)
    def stats_page() -> str:
        return PAGE.format(body="<h1>How the agent is doing</h1>" + stats.render(stats.collect(engine)))

    if (frontend_dist / "index.html").exists():
        app.mount("/app", StaticFiles(directory=frontend_dist, html=True), name="frontend")

    return app


app = create_app()
