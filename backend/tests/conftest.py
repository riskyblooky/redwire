"""Shared pytest fixtures and fakes for the RedWire backend suite.

Two layers live here:

1. **Pure-unit fakes** (``FakeDb``, ``FakeScalarResult``, ``make_fake_user``)
   — lightweight stand-ins so a test can exercise a helper that expects an
   ``AsyncSession`` / a ``User`` without touching a database. This mirrors
   the fakes that several existing tests hand-rolled inline; they're
   centralised here so new tests don't copy-paste them.

2. **DB-integration harness** (``db_engine``, ``db_session``, ``client``,
   ``make_user``, ``authenticate_as``) — a real async Postgres session and an
   httpx ``AsyncClient`` bound to the FastAPI app, so router endpoints can be
   driven end-to-end. Each test runs inside a transaction that is rolled back
   on teardown, so tests never see each other's writes and the DB is never
   left dirty.

The integration layer needs a Postgres database (the app models use
Postgres-specific types and an at-rest-encrypted column). It points at
``TEST_DATABASE_URL`` if set, otherwise derives ``<db>_test`` from the app's
``DATABASE_URL``. Create it once with::

    docker compose exec postgres psql -U redwire -d postgres -c "CREATE DATABASE redwire_test;"

Run the suite inside the backend container so the env (VAULT_ENCRYPTION_KEY,
JWT_SECRET, DB network) is present::

    docker compose exec backend python -m pytest
"""

from __future__ import annotations

import os
import uuid

# Rate-limit counters stay in-process for tests: Redis-backed buckets would
# carry over between runs and across tests sharing the fallback bucket.
os.environ.setdefault("RATE_LIMIT_STORAGE_URI", "memory://")
# Response models (schemas.base.ResponseModel) reject undeclared keys under
# test, so a handler that drifts from its model fails here, not silently.
os.environ.setdefault("REDWIRE_STRICT_RESPONSES", "1")
from typing import Any, Callable, Optional

import pytest
from starlette.requests import Request  # module level: FastAPI resolves the override's string annotation here
import pytest_asyncio
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


# ─────────────────────────────────────────────────────────────────────────
# 1. Pure-unit fakes (no DB)
# ─────────────────────────────────────────────────────────────────────────


class FakeScalarResult:
    """Stand-in for the object returned by ``await session.execute(...)``.

    Covers the handful of accessors router/helper code actually calls on a
    result: ``scalar_one_or_none``, ``scalar``, ``scalars().all()``,
    ``scalars().first()``. Queue whichever value the code-under-test expects
    to pull.
    """

    def __init__(self, value: Any = None, *, many: Optional[list] = None):
        self._value = value
        self._many = many if many is not None else ([] if value is None else [value])

    def scalar_one_or_none(self):
        return self._value

    def scalar(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return list(self._many)

    def first(self):
        return self._many[0] if self._many else None


class FakeDb:
    """Minimal async ``AsyncSession`` fake.

    ``execute`` pops the next queued result (or returns an empty
    ``FakeScalarResult`` when the queue is drained). ``add`` / ``commit`` /
    ``rollback`` / ``refresh`` / ``flush`` / ``delete`` are recorded so a test
    can assert on them without a real transaction.
    """

    def __init__(self, results: Optional[list] = None):
        self._results = list(results or [])
        self.added: list = []
        self.deleted: list = []
        self.commit_count = 0
        self.rollback_count = 0
        self.flush_count = 0

    async def execute(self, _query, *args, **kwargs):
        if self._results:
            nxt = self._results.pop(0)
            return nxt if isinstance(nxt, FakeScalarResult) else FakeScalarResult(nxt)
        return FakeScalarResult(None)

    # AsyncSession's pending-change sets (create_activity_log reads them).
    # ``deleted`` above doubles as the record of delete() calls.
    new: tuple = ()
    dirty: tuple = ()

    def begin_nested(self):
        import contextlib

        @contextlib.asynccontextmanager
        async def _savepoint():
            yield self
        return _savepoint()

    def add(self, obj):
        self.added.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        self.commit_count += 1

    async def rollback(self):
        self.rollback_count += 1

    async def flush(self):
        self.flush_count += 1

    async def refresh(self, obj, *args, **kwargs):
        return obj

    async def close(self):
        pass


def make_fake_user(role: str = "operator", **overrides) -> Any:
    """Build a ``User``-shaped object for pure-unit tests that only read
    attributes (``id``, ``role``, ``is_active``, ...). Uses the real
    ``UserRole`` enum so ``.role.value`` comparisons behave like production.
    """
    from types import SimpleNamespace

    from models.user import UserRole

    role_enum = role if isinstance(role, UserRole) else UserRole(role)
    attrs = dict(
        id=str(uuid.uuid4()),
        username=f"user_{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.local",
        role=role_enum,
        is_active=True,
        groups=[],
    )
    attrs.update(overrides)
    return SimpleNamespace(**attrs)


# ─────────────────────────────────────────────────────────────────────────
# 2. DB-integration harness (real Postgres + httpx client)
# ─────────────────────────────────────────────────────────────────────────


def _test_db_url() -> str:
    explicit = os.getenv("TEST_DATABASE_URL")
    if explicit:
        return explicit
    app_url = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://redwire:changeme@postgres:5432/redwire",
    )
    # Swap the trailing database name for "<name>_test" without disturbing
    # host/credentials. rsplit keeps any '/' that appears earlier in creds.
    base, _, name = app_url.rpartition("/")
    return f"{base}/{name}_test"


@pytest.fixture(autouse=True)
def _app_session_tripwire(monkeypatch, request):
    """Code that opens its own session (``AsyncSessionLocal()``: background
    tasks, websocket handlers, plugins) bypasses the test session and lands
    on the app's DATABASE_URL — the dev database, invisible to the test and
    never rolled back. Every binding of the factory is swapped for one that
    raises and fails the test, so a new path can't do that silently. A test
    exercising such a path patches the binding itself (its setattr runs
    after this one); ``@pytest.mark.app_sessions`` opts out."""
    if request.node.get_closest_marker("app_sessions"):
        yield
        return
    import sys
    import traceback
    import database

    real = database.AsyncSessionLocal
    opened: list = []

    def _tripwire(*_a, **_k):
        opened.append("".join(traceback.format_stack(limit=6)[:-1]))
        raise RuntimeError("test opened a session on the app database (AsyncSessionLocal)")

    for mod in list(sys.modules.values()):
        if getattr(mod, "AsyncSessionLocal", None) is real:
            monkeypatch.setattr(mod, "AsyncSessionLocal", _tripwire)
    yield
    if opened:
        pytest.fail("opened AsyncSessionLocal() against the app database:\n" + opened[0], pytrace=False)


@pytest.fixture(autouse=True)
def _no_security_event_recording(monkeypatch):
    """record_security_event writes through the app's own session factory —
    the real database, not the test one. Off by default; tests that check
    events use the ``security_events_on`` fixture."""
    from utils import security_events
    monkeypatch.setattr(security_events, "_enabled", False)


@pytest.fixture(autouse=True)
def security_notices(monkeypatch):
    """Password / 2FA notices go out on the app's own session once the change
    commits. Collected here instead: [(address, event), ...]."""
    from utils import account_notices
    sent = []

    async def _collect(to_email, event, username, name):
        sent.append((to_email, event))
    monkeypatch.setattr(account_notices, "deliver", _collect)
    return sent


@pytest.fixture(autouse=True)
def _fresh_rate_limits(monkeypatch):
    """Each test starts with empty rate-limit buckets (they're in-process and
    keyed on one shared fallback IP), and the per-account step-up budget off
    Redis, which belongs to another event loop. Tests of either set them up
    themselves."""
    from rate_limit import limiter
    from utils import stepup_throttle

    async def _no_redis():
        return None
    limiter.reset()
    monkeypatch.setattr(stepup_throttle, "_redis", _no_redis)


@pytest.fixture(autouse=True)
def _automations_inline(monkeypatch):
    """Background automations open their own session on the app's factory —
    the real database. Run them inline on the caller's (test) session."""
    from utils import collaboration
    monkeypatch.setattr(collaboration, "AUTOMATION_INLINE", True)


@pytest.fixture
def security_events_on(db_session, monkeypatch):
    """Record security events into the test session."""
    from utils import security_events

    class _Session:
        """Writes into the test session; ``commit`` only flushes — a real
        commit would expire the request's own ORM objects, which production
        (a separate session) never does."""
        add = staticmethod(db_session.add)

        async def commit(self):
            await db_session.flush()

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False
    monkeypatch.setattr(security_events, "_enabled", True)
    monkeypatch.setattr(security_events, "_session_factory", lambda: _Ctx())
    return db_session


@pytest_asyncio.fixture(scope="session")
async def db_engine():
    """Session-scoped engine against the test database.

    Drops and recreates the ``public`` schema once per session, then builds
    every table from the models' metadata. Recreating the schema (rather than
    just ``drop_all``) guarantees a clean slate even if a previous crashed run
    left Postgres enum types behind.
    """
    # Importing main registers every model on Base.metadata and gives us the
    # configured FastAPI app. No DB work happens at import time.
    import main  # noqa: F401
    from database import Base

    engine = create_async_engine(_test_db_url(), poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        # Findings reference finding_statuses.key; the migration seeds the
        # built-in statuses, so the metadata-built schema needs them too.
        from models.finding_status import FindingStatusDef
        from utils.status_roles import FINDING_STATUS_DEFAULTS
        await conn.execute(FindingStatusDef.__table__.insert(), [
            {"id": f"fs-{d['key']}", "sort_order": i, **d}
            for i, d in enumerate(FINDING_STATUS_DEFAULTS, 1)
        ])
        from models.detection_result import DetectionResultDef
        from utils.status_roles import DETECTION_RESULT_DEFAULTS
        await conn.execute(DetectionResultDef.__table__.insert(), [
            {"id": f"dr-{d['key']}", "sort_order": i, **d}
            for i, d in enumerate(DETECTION_RESULT_DEFAULTS, 1)
        ])
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    """Function-scoped session wrapped in a transaction that is rolled back.

    Uses the SQLAlchemy "join an external transaction" recipe so that even
    when the code-under-test calls ``session.commit()`` (many routers do), the
    commit only releases a SAVEPOINT — the outer transaction is still rolled
    back on teardown, leaving the database pristine for the next test.
    """
    async with db_engine.connect() as conn:
        await conn.begin()
        await conn.begin_nested()
        Session = async_sessionmaker(bind=conn, expire_on_commit=False, autoflush=False)
        session = Session()

        @event.listens_for(session.sync_session, "after_transaction_end")
        def _restart_savepoint(sess, trans):
            # When the app's commit ends the SAVEPOINT, immediately open a
            # fresh one so subsequent statements stay inside the outer
            # (rolled-back) transaction.
            if conn.closed:
                return
            if not conn.in_nested_transaction():
                conn.sync_connection.begin_nested()

        try:
            yield session
        finally:
            await session.close()
        # Exiting the `async with` rolls the outer transaction back.


@pytest_asyncio.fixture
async def client(db_session):
    """httpx AsyncClient bound to the FastAPI app with ``get_db`` overridden
    to the test session.

    No auth override is applied here — use this to test unauthenticated paths
    (401s, the login endpoint). For authenticated calls, use
    ``authenticate_as`` to install a current-user override.

    The client is built with ASGITransport WITHOUT running the app lifespan,
    so the heavy startup work (plugin discovery, seed routines, at-rest
    backfills, bloom-filter load, intel refresh) never runs during tests.
    """
    from httpx import ASGITransport, AsyncClient

    import main
    from database import get_db

    async def _override_get_db():
        from utils.storage_tx import settle
        try:
            yield db_session
        finally:
            await settle(db_session)  # as get_db: run the storage work the request committed

    main.app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=main.app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        ac.db_session = db_session      # for helpers that go below the HTTP layer
        yield ac
    main.app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def make_user(db_session) -> Callable:
    """Factory that inserts a real ``User`` row into the test session.

    Usage::

        admin = await make_user(role="admin")
        op = await make_user(role="operator", username="alice")
    """
    from auth.password import get_password_hash
    from models.user import User, UserRole

    created: list[User] = []

    async def _make(
        role: str = "operator",
        password: str = "Sup3rSecret!pw",
        **overrides,
    ) -> User:
        role_enum = role if isinstance(role, UserRole) else UserRole(role)
        suffix = uuid.uuid4().hex[:8]
        fields = dict(
            id=str(uuid.uuid4()),
            username=f"user_{suffix}",
            email=f"{suffix}@test.local",
            hashed_password=get_password_hash(password),
            full_name="Test User",
            role=role_enum,
            is_active=True,
        )
        fields.update(overrides)
        user = User(**fields)
        db_session.add(user)
        await db_session.flush()
        # Re-load with the same eager options production's get_current_user
        # uses (selectinload(groups); recovery_codes is lazy="selectin" so it
        # loads on the query). Without this, serializing a UserResponse would
        # trip a lazy-load outside the async context (MissingGreenlet).
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        user = (
            await db_session.execute(
                select(User).where(User.id == user.id).options(selectinload(User.groups))
            )
        ).scalar_one()
        created.append(user)
        return user

    return _make


@pytest.fixture
def authenticate_as() -> Callable:
    """Return a helper that installs a ``get_current_user`` override so
    subsequent requests through ``client`` are authenticated as ``user``.

    Overriding the dependency (rather than minting a real JWT) keeps tests
    fast and sidesteps Redis (blacklist lookups) and the last-active
    middleware. ``require_roles(...)`` resolves through ``get_current_user``,
    so role-gated routes still enforce correctly against the injected user.
    """
    import main
    from fastapi import HTTPException
    from auth.dependencies import _enforce_password_change, get_current_user

    def _auth(user) -> None:
        # Everything the real JWT branch does after resolving the user, so a
        # route can't pass here and fail in production: the inactive and
        # must-change-password refusals, and the request state other code
        # reads (the admin-audit middleware's actor, the API-token flag).
        async def _override(request: Request):
            if not user.is_active:
                raise HTTPException(status_code=403, detail="Inactive user")
            request.state.api_token_permission = None
            request.state.auth_user_id = user.id
            _enforce_password_change(request, user)
            return user

        main.app.dependency_overrides[get_current_user] = _override
        main.app.state.test_user = user

    yield _auth
    main.app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def bearer(monkeypatch):
    """Real JWT auth headers for a user: ``bearer(user)`` -> {"Authorization": ...}.
    Goes through get_current_user (unlike ``authenticate_as``), with the Redis
    blacklist check stubbed out."""
    import auth.dependencies as deps
    from auth.jwt import create_access_token
    monkeypatch.setattr(deps, "is_token_blacklisted", lambda _t: False)
    return lambda user: {"Authorization": f"Bearer {create_access_token({'sub': user.id})}"}
