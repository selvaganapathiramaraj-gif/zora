"""The web app: a JSON API for the React front end, behind sign-in.

Run: .venv/bin/uvicorn app.web.main:app --host 127.0.0.1 --port 8000

  /app/            React front end (built from ../frontend into frontend/dist)
  /api/login       POST {"username", "password"} -> sets the session cookie
  /api/logout      POST
  /api/me          the signed-in user, or 401
  /api/drafts      POST {"notes": "...", "as_notes": false, "as_question": false} -> the
                   assessment as JSON, {"kind": "answer"} for a question about Zoho, or
                   {"kind": "routed"} when the text is neither (signed in)
  /api/stats       recent runs, counts and codes only (signed in)
  /api/health      database, Ollama and both models (no sign-in; booleans only)

Accounts: python -m app.auth.users add USERNAME "Name". Every POST must carry
the X-ZORA-Request header: browsers will not send a custom header from another
site without permission (CORS), which this app never grants, so other sites
cannot submit requests with a user's cookie.

Notes are used for one request and not stored or logged; each draft is
recorded in agent_runs as counts and codes only, with the user who ran it.
One draft runs at a time, because the local model needs most of the memory.
"""

import logging
import threading
from collections.abc import Callable
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app import auth
from app.agent import observe, serialize
from app.agent.extract import ExtractionError
from app.agent.llm import LLMError, OllamaLLM
from app.agent.answer import Answered
from app.agent.pipeline import Assessment, Routed
from app.config import settings
from app.retrieval.embeddings import EmbeddingError, OllamaEmbedder
from app.web import stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per Ollama call is noise
log = logging.getLogger("zora.web")

MAX_NOTES_CHARS = 20_000
REQUEST_HEADER = "X-ZORA-Request"
FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
ENGINE = create_engine(settings.database_url, pool_pre_ping=True)
AGENT_ERRORS = (ExtractionError, LLMError, EmbeddingError)


def real_assessment(notes: str, user_id: str | None = None, as_notes: bool = False,
                    as_question: bool = False) -> Assessment | Routed | Answered:
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    return observe.run_and_record(ENGINE, llm, embedder, notes, user_id=user_id, as_notes=as_notes,
                                  as_question=as_question)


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


LOCAL_ADDRESSES = {"127.0.0.1", "::1"}


def client_address(request: Request, trust_cloudflare: bool) -> str:
    """The visitor's address, for sign-in lockout. Never trusts the header from a remote caller."""
    direct = request.client.host if request.client else "unknown"
    if trust_cloudflare and direct in LOCAL_ADDRESSES:
        forwarded = request.headers.get("CF-Connecting-IP", "").strip()
        if forwarded:
            return forwarded
    return direct


class DraftRequest(BaseModel):
    notes: str
    # The consultant chose to treat the text as client notes, or as a question about Zoho,
    # so the router is skipped.
    as_notes: bool = False
    as_question: bool = False


class LoginRequest(BaseModel):
    username: str
    password: str


def create_app(
    assess: Callable[..., Assessment | Routed] = real_assessment,
    checks: Callable[[], dict] = real_checks,
    engine: Engine = ENGINE,
    frontend_dist: Path = FRONTEND_DIST,
    limiter: auth.LoginLimiter | None = None,
    trust_cloudflare: bool | None = None,
) -> FastAPI:
    trust_cloudflare = settings.trust_cloudflare_header if trust_cloudflare is None else trust_cloudflare
    app = FastAPI(title="ZORA", docs_url=None, redoc_url=None, openapi_url=None)
    busy = threading.Lock()
    limiter = limiter or auth.LoginLimiter(settings.login_max_failures, settings.login_lockout_minutes * 60)

    @app.middleware("http")
    async def require_request_header(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(REQUEST_HEADER) != "1":
            return JSONResponse({"detail": "Missing request header."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    def signed_in(request: Request) -> auth.SignedIn:
        user = auth.session_user(engine, request.cookies.get(auth.COOKIE_NAME))
        if user is None:
            raise _Unauthorized()
        return user

    @app.exception_handler(_Unauthorized)
    def unauthorized(request: Request, exc: "_Unauthorized") -> JSONResponse:
        return JSONResponse({"detail": "Please sign in."}, status_code=401)

    @app.post("/api/login")
    def login(body: LoginRequest, request: Request, response: Response):
        client = client_address(request, trust_cloudflare)
        keys = (f"user:{body.username.strip().lower()}", f"ip:{client}")
        if limiter.locked(*keys):
            return JSONResponse(
                {"detail": f"Too many failed attempts. Try again in {settings.login_lockout_minutes} minutes."},
                status_code=429,
            )
        user = auth.authenticate(engine, body.username, body.password)
        if user is None:
            limiter.failed(*keys)
            log.warning("sign-in failed for a username from %s", client)
            return JSONResponse({"detail": "Wrong username or password."}, status_code=401)
        limiter.succeeded(*keys)
        token = auth.start_session(engine, user, settings.session_hours)
        response.set_cookie(
            auth.COOKIE_NAME, token, max_age=settings.session_hours * 3600, httponly=True,
            secure=settings.cookie_secure, samesite="strict", path="/",
        )
        log.info("signed in: %s", user.username)
        return {"username": user.username, "display_name": user.display_name}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        auth.end_session(engine, request.cookies.get(auth.COOKIE_NAME))
        response.delete_cookie(auth.COOKIE_NAME, path="/")
        return {"ok": True}

    @app.get("/api/me")
    def me(user: auth.SignedIn = Depends(signed_in)):
        return {"username": user.username, "display_name": user.display_name}

    @app.post("/api/drafts")
    def create_draft(body: DraftRequest, user: auth.SignedIn = Depends(signed_in)) -> JSONResponse:
        notes = body.notes
        if not notes.strip():
            return JSONResponse({"detail": "Please paste the client notes."}, status_code=400)
        if len(notes) > MAX_NOTES_CHARS:
            message = f"The notes are too long ({len(notes):,} characters; the limit is {MAX_NOTES_CHARS:,})."
            return JSONResponse({"detail": message}, status_code=400)
        if not busy.acquire(blocking=False):
            return JSONResponse({"detail": "Another draft is being created. Please try again in a minute."}, status_code=503)
        try:
            result = assess(notes, user_id=user.id, as_notes=body.as_notes, as_question=body.as_question)
        except AGENT_ERRORS as exc:
            message = f"The draft could not be created: {exc}. Check that Ollama is running, then try again."
            return JSONResponse({"detail": message}, status_code=502)
        finally:
            busy.release()
        return JSONResponse(serialize.to_dict(result))

    @app.get("/api/stats")
    def stats_json(user: auth.SignedIn = Depends(signed_in)) -> dict:
        return stats.to_json(stats.collect(engine))

    @app.get("/api/health")
    def health() -> JSONResponse:
        result = checks()
        ok = all(result.values())
        return JSONResponse({"status": "ok" if ok else "degraded", **result}, status_code=200 if ok else 503)

    @app.get("/")
    def root() -> RedirectResponse:
        return RedirectResponse("/app/")

    if (frontend_dist / "index.html").exists():
        app.mount("/app", StaticFiles(directory=frontend_dist, html=True), name="frontend")

    return app


class _Unauthorized(Exception):
    pass


app = create_app()
