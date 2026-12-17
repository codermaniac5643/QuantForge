# tests/conftest.py

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from quantforge.database.base import Base
from quantforge.database.models import paper  # noqa: F401 — registers model with Base
from quantforge.database.models import agent  # noqa: F401 — registers the audit tables with Base
from quantforge.database.models import prices  # noqa: F401 — registers the live price table with Base
from quantforge.database.models import auth  # noqa: F401 — registers the web sign-in tables with Base
from quantforge.database.models import strategy  # noqa: F401 — registers the strategy spec table (the Papers page)
from quantforge.database.models import backtest  # noqa: F401 — registers the backtest run table (deleting a spec checks it)


TEST_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/quantforge_test"


@pytest.fixture(scope="session")
def engine():
    """
    Create a test database engine once for the entire test session.
    Uses a separate `quantforge_test` database — never touches the real one.
    """
    _engine = create_engine(TEST_DATABASE_URL)
    Base.metadata.create_all(_engine)   # create all tables
    yield _engine
    Base.metadata.drop_all(_engine)     # drop all tables when session ends
    _engine.dispose()


@pytest.fixture(scope="function")
def session(engine):
    """
    Provide a clean database session for each test.
    Wraps each test in a transaction that is rolled back after the test —
    so tests never affect each other, and the database stays clean.
    """
    connection = engine.connect()
    transaction = connection.begin()
    Session = sessionmaker(bind=connection)
    db_session = Session()

    yield db_session

    db_session.close()
    transaction.rollback()
    connection.close()

@pytest.fixture(scope="function")
def session_factory(engine):
    """
    A session maker for code that opens and commits its own sessions (the web sign-in).
    Each commit only releases a savepoint inside one outer transaction, rolled back after the test.
    """
    connection = engine.connect()
    transaction = connection.begin()
    factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint",
                           expire_on_commit=False)
    yield factory
    transaction.rollback()
    connection.close()


TEST_USER, TEST_PASSWORD = "tester", "correct horse battery"


@pytest.fixture(scope="function")
def auth_service(session_factory, tmp_path):
    """A sign-in service with one user (TEST_USER / TEST_PASSWORD) and its own secret file."""
    from quantforge.auth.service import AuthSettings, AuthService, load_or_create_secret

    settings = AuthSettings(session_hours=12, max_failed_attempts=5, lock_minutes=15, min_password_length=12,
                            secret_file=str(tmp_path / "secret.key"), issuer="quantforge", audience="quantforge-web",
                            session_cookie="qf_session", csrf_cookie="qf_csrf",
                            allowed_hosts=["127.0.0.1", "localhost"])
    service = AuthService(settings, load_or_create_secret(tmp_path / "auth" / "secret.key"), session_factory)
    service.add_user(TEST_USER, TEST_PASSWORD)
    return service


def sign_in(client) -> None:
    """Sign a TestClient in and give it the CSRF header the page would send."""
    response = client.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = client.cookies.get("qf_csrf")


@pytest.fixture(autouse=True)
def _the_test_user_owns_the_project_folder(monkeypatch):
    """Tests sign in as TEST_USER against a test database; without this the web app would look the owner up in
    the real database and make per-person folders inside the project."""
    monkeypatch.setenv("QUANTFORGE_WORKSPACE_OWNER", "tester")
