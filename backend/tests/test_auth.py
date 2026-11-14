import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app import auth
from app.auth import users as users_cli
from app.db.models import Base, User, UserSession
from app.web.main import REQUEST_HEADER, create_app
from tests.fakes import fake_assessment

PASSWORD = "correct horse battery"
HEADERS = {REQUEST_HEADER: "1"}


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


@pytest.fixture
def user(engine):
    auth.create_user(engine, "Priya", "Priya R", PASSWORD)
    return "priya"


def client(engine, **options):
    options.setdefault("assess", lambda notes, user_id=None, as_notes=False, as_question=False: fake_assessment())
    return TestClient(create_app(checks=lambda: {"database": True}, engine=engine, **options))


def sign_in(app, username="priya", password=PASSWORD):
    return app.post("/api/login", json={"username": username, "password": password}, headers=HEADERS)


def test_password_is_stored_only_as_a_hash(engine, user):
    with Session(engine) as session:
        stored = session.scalar(select(User.password_hash))
    assert PASSWORD not in stored and stored.startswith("$argon2")


def test_short_passwords_and_duplicate_users_are_refused(engine, user):
    with pytest.raises(auth.AuthError, match="at least"):
        auth.create_user(engine, "kumar", "Kumar", "short")
    with pytest.raises(auth.AuthError, match="already exists"):
        auth.create_user(engine, "PRIYA", "Again", PASSWORD)


def test_sign_in_sets_a_strict_http_only_cookie_and_me_works(engine, user):
    app = client(engine)
    response = sign_in(app, username=" Priya ")
    assert response.status_code == 200 and response.json() == {"username": "priya", "display_name": "Priya R"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert app.get("/api/me").json()["username"] == "priya"


def test_session_token_is_stored_only_as_a_hash(engine, user):
    app = client(engine)
    sign_in(app)
    token = app.cookies.get(auth.COOKIE_NAME)
    with Session(engine) as session:
        stored = session.scalar(select(UserSession.token_hash))
    assert token and token != stored and len(stored) == 64


def test_wrong_password_and_unknown_user_get_the_same_answer(engine, user):
    app = client(engine)
    wrong = sign_in(app, password="not the password")
    unknown = sign_in(app, username="nobody")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Wrong username or password."}


def test_repeated_failures_lock_the_account(engine, user):
    app = client(engine, limiter=auth.LoginLimiter(max_failures=3, lockout_seconds=900))
    for _ in range(3):
        assert sign_in(app, password="wrong password!").status_code == 401
    locked = sign_in(app)  # right password, but locked
    assert locked.status_code == 429 and "Too many failed attempts" in locked.json()["detail"]


def test_behind_the_tunnel_one_visitor_cannot_lock_out_another(engine, user):
    auth.create_user(engine, "kumar", "Kumar S", PASSWORD)
    # As cloudflared does: every request reaches the app from this machine.
    app = TestClient(
        create_app(lambda notes, user_id=None, as_notes=False, as_question=False: fake_assessment(), checks=lambda: {"database": True}, engine=engine,
                   limiter=auth.LoginLimiter(max_failures=3, lockout_seconds=900), trust_cloudflare=True),
        client=("127.0.0.1", 50000),
    )
    attacker = {**HEADERS, "CF-Connecting-IP": "203.0.113.9"}
    for name in ("priya", "kumar", "someone"):  # 3 failures from one address
        app.post("/api/login", json={"username": name, "password": "wrong password!"}, headers=attacker)
    assert app.post("/api/login", json={"username": "x", "password": "y"}, headers=attacker).status_code == 429
    colleague = {**HEADERS, "CF-Connecting-IP": "198.51.100.7"}
    assert app.post("/api/login", json={"username": "kumar", "password": PASSWORD}, headers=colleague).status_code == 200


def test_cloudflare_header_is_ignored_unless_trusted_and_local():
    from starlette.requests import Request

    from app.web.main import client_address

    def request(host):
        return Request({"type": "http", "client": (host, 1234), "headers": [(b"cf-connecting-ip", b"203.0.113.9")]})

    assert client_address(request("127.0.0.1"), trust_cloudflare=True) == "203.0.113.9"
    assert client_address(request("127.0.0.1"), trust_cloudflare=False) == "127.0.0.1"
    assert client_address(request("192.0.2.50"), trust_cloudflare=True) == "192.0.2.50"  # remote callers cannot fake it


def test_lockout_ends_after_the_waiting_time():
    now = [0.0]
    limiter = auth.LoginLimiter(max_failures=2, lockout_seconds=60, clock=lambda: now[0])
    limiter.failed("user:a")
    limiter.failed("user:a")
    assert limiter.locked("user:a")
    now[0] = 61
    assert not limiter.locked("user:a")


def test_disabled_users_cannot_sign_in_and_lose_their_session(engine, user):
    app = client(engine)
    sign_in(app)
    with Session(engine) as session, session.begin():
        session.execute(update(User).values(active=False))
    assert app.get("/api/me").status_code == 401
    assert sign_in(app).status_code == 401


def test_sign_out_ends_the_session(engine, user):
    app = client(engine)
    sign_in(app)
    token = app.cookies.get(auth.COOKIE_NAME)
    assert app.post("/api/logout", headers=HEADERS).status_code == 200
    assert auth.session_user(engine, token) is None


def test_expired_sessions_do_not_work(engine, user):
    app = client(engine)
    sign_in(app)
    with Session(engine) as session, session.begin():
        session.execute(update(UserSession).values(expires_at=text("now() - interval '1 minute'")))
    assert app.get("/api/me").status_code == 401


@pytest.mark.parametrize("method, path", [("get", "/api/me"), ("get", "/api/stats"), ("post", "/api/drafts")])
def test_protected_routes_need_sign_in(engine, method, path):
    app = client(engine)
    response = getattr(app, method)(path, **({"json": {"notes": "x"}, "headers": HEADERS} if method == "post" else {}))
    assert response.status_code == 401


def test_posts_without_the_request_header_are_refused(engine, user):
    app = client(engine)
    assert app.post("/api/login", json={"username": "priya", "password": PASSWORD}).status_code == 403
    sign_in(app)
    assert app.post("/api/drafts", json={"notes": "notes"}).status_code == 403


def test_health_needs_no_sign_in_and_root_goes_to_the_app(engine):
    app = client(engine)
    assert app.get("/api/health").status_code == 200
    root = app.get("/", follow_redirects=False)
    assert root.status_code in (302, 307) and root.headers["location"] == "/app/"


def test_drafts_record_who_ran_them(engine, user):
    seen = []
    app = client(engine, assess=lambda notes, user_id=None, as_notes=False, as_question=False: seen.append(user_id) or fake_assessment())
    sign_in(app)
    assert app.post("/api/drafts", json={"notes": "notes"}, headers=HEADERS).status_code == 200
    with Session(engine) as session:
        expected = str(session.scalar(select(User.id)))
    assert seen == [expected]


# Command line


def test_cli_adds_lists_and_disables_users(engine, monkeypatch, capsys):
    monkeypatch.setattr(users_cli, "create_engine", lambda url: engine)
    assert users_cli.main(["add", "Kumar", "Kumar S"], ask_password=lambda: PASSWORD) == 0
    assert auth.authenticate(engine, "kumar", PASSWORD) is not None
    assert users_cli.main(["list"]) == 0 and "kumar" in capsys.readouterr().out
    assert users_cli.main(["disable", "kumar"]) == 0
    assert auth.authenticate(engine, "kumar", PASSWORD) is None
    assert users_cli.main(["password", "nobody"], ask_password=lambda: PASSWORD) == 1
