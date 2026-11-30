"""Root logging configuration for the backend.

Uvicorn configures only its own loggers, so without this every
``logger.info`` in the app (LDAP debug traces, automation actions,
retention and Bloom-filter progress) was dropped: the root logger's
default level is WARNING and it has no handler. ``LOG_LEVEL`` (default
INFO) sets the level; chatty client libraries stay at WARNING.
"""

from __future__ import annotations

import logging
import os

_QUIET = ("httpx", "httpcore", "botocore", "boto3", "s3transfer", "urllib3", "asyncio", "multipart")


def configure_logging() -> None:
    name = (os.getenv("LOG_LEVEL") or "INFO").strip().upper()
    level = logging.getLevelName(name)
    if not isinstance(level, int):
        level = logging.INFO
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(handler)
    root.setLevel(level)
    # SQL_ECHO attaches SQLAlchemy's own handler; don't print each line twice.
    logging.getLogger("sqlalchemy.engine").propagate = False
    for lib in _QUIET:
        logging.getLogger(lib).setLevel(max(level, logging.WARNING))
    if not isinstance(logging.getLevelName(name), int):
        logging.getLogger(__name__).warning("LOG_LEVEL=%r is not a logging level; using INFO", name)
