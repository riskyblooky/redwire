"""App loggers reach the output at INFO: uvicorn configures only its own
loggers, so logger.info lines (LDAP debug traces, automation actions)
used to be dropped in prod."""

from __future__ import annotations

import logging

from logging_setup import configure_logging


def test_info_is_on_by_default_and_libraries_stay_quiet(monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    configure_logging()
    assert logging.getLogger("auth.ldap_auth").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)


def test_log_level_env(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "warning")
    configure_logging()
    assert not logging.getLogger("auth.ldap_auth").isEnabledFor(logging.INFO)
    monkeypatch.setenv("LOG_LEVEL", "chatty")  # not a level: falls back to INFO
    configure_logging()
    assert logging.getLogger("auth.ldap_auth").isEnabledFor(logging.INFO)
    monkeypatch.delenv("LOG_LEVEL")
    configure_logging()
