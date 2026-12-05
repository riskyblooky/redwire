from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
import os
import config

DATABASE_URL = config.database_url()
SQL_ECHO = os.getenv("SQL_ECHO", "false").lower() == "true"

# Create async engine
engine = create_async_engine(
    DATABASE_URL,
    echo=SQL_ECHO,
    future=True,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20
)

# Create async session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

from sqlalchemy import Column, String, DateTime, ForeignKey
from datetime import datetime, timezone

# Base class for models
class Base(DeclarativeBase):
    pass

class AuditMixin:
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    created_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

# Dependency to get database session
async def get_db():
    """Request-scoped session. The route handler owns the transaction and
    commits it.

    Commit contract for helpers that take a ``db``: they add / flush and
    leave the commit to the caller, unless their docstring says "Commits
    the caller's session" (activity log, attachments, backfills, settings
    writers). Helpers that open their own session say "Uses and commits its
    own session" (security events, live-edit saves) - their write survives
    the caller's rollback. tests/test_backend_internals.py checks that every
    helper that commits says so.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
            # Storage work tied to this session's transaction: delete uploads
            # that never got committed, and objects whose rows were deleted.
            from utils.storage_tx import settle
            await settle(session)
