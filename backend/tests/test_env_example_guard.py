"""Every environment variable the backend reads is in .env.example (as a
setting, or under "Not set here" with where it comes from), so an operator
can find every knob in one file. Six caps once shipped undocumented
(relapse review: five DOCX_* and TEMPLATE_IMPORT_MAX_BYTES).

Reads are found with the AST: ``os.getenv("X")``, ``os.environ.get("X")``,
``os.environ["X"]`` and ``os.environ.setdefault("X", ...)``. A read whose
name isn't a literal (a helper taking the name) must be listed in
``INDIRECT`` with the names it is called with, so a new one can't slip
past the check."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ENV_EXAMPLE = BACKEND.parent / ".env.example"

#: file (relative to backend/) → the names its non-literal reads receive.
INDIRECT = {
    "utils/retention.py": {"ACTIVITY_PING_RETENTION_DAYS", "NOTIFICATION_RETENTION_DAYS",
                           "ACTIVITY_LOG_RETENTION_DAYS"},
    "routers/security_center.py": {"VAULT_ENCRYPTION_KEY", "TOTP_ENCRYPTION_KEY"},
    "rotate_encryption_keys.py": {"VAULT_ENCRYPTION_KEY", "TOTP_ENCRYPTION_KEY"},
    "utils/reports/paged/__init__.py": {"PDF_RENDER_TIMEOUT_S", "PDF_RENDER_MAX_RSS_MB", "PDF_RENDER_MAX_AS_MB"},
    "utils/reports/render_slot.py": {"PDF_RENDER_QUEUE_WAIT_S", "PDF_RENDER_TIMEOUT_S", "DOCX_RENDER_TIMEOUT_S"},
    "utils/reports/jobs.py": {"REPORT_JOB_RESULT_TTL_S", "REPORT_JOB_LEASE_S", "REPORT_JOB_MAX_PER_USER",
                              "REPORT_JOB_MAX_QUEUE"},
}


def _is_environ(node) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "environ"
            and isinstance(node.value, ast.Name) and node.value.id == "os")


def _reads(tree):
    """(name or None, lineno) for every environment read in a module."""
    for node in ast.walk(tree):
        arg = None
        if isinstance(node, ast.Call):
            f = node.func
            if (isinstance(f, ast.Attribute) and f.attr == "getenv" and isinstance(f.value, ast.Name)
                    and f.value.id == "os") or (isinstance(f, ast.Attribute) and f.attr in ("get", "setdefault")
                                                and _is_environ(f.value)):
                if not node.args:
                    continue
                arg = node.args[0]
            else:
                continue
        elif isinstance(node, ast.Subscript) and _is_environ(node.value):
            arg = node.slice
        else:
            continue
        name = arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None
        yield name, node.lineno


def _backend_reads():
    literal: dict[str, str] = {}
    indirect: dict[str, list[int]] = {}
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests/", "alembic/versions/")) or "/node_modules/" in rel:
            continue
        for name, line in _reads(ast.parse(path.read_text(encoding="utf-8"), filename=rel)):
            if name is None:
                indirect.setdefault(rel, []).append(line)
            else:
                literal.setdefault(name, f"{rel}:{line}")
    return literal, indirect


def test_every_env_var_the_backend_reads_is_in_env_example():
    if not ENV_EXAMPLE.is_file():
        pytest.skip(".env.example isn't mounted here (the dev compose mounts it at /.env.example)")
    documented = ENV_EXAMPLE.read_text(encoding="utf-8")
    literal, indirect = _backend_reads()

    unlisted = {f: lines for f, lines in indirect.items() if f not in INDIRECT}
    assert not unlisted, ("environment reads with a non-literal name; add the file and the names it "
                          f"reads to INDIRECT: {unlisted}")
    names = dict(literal)
    for f, extra in INDIRECT.items():
        for n in extra:
            names.setdefault(n, f)

    missing = sorted(f"{n} ({where})" for n, where in names.items()
                     if not re.search(rf"(?<![A-Z0-9_]){re.escape(n)}(?![A-Z0-9_])", documented))
    assert not missing, "read by the backend but not in .env.example: " + ", ".join(missing)


def test_the_scan_sees_every_form():
    src = ('import os\nos.getenv("A_ONE")\nos.environ.get("B_TWO", "x")\nos.environ["C_THREE"]\n'
           'os.environ.setdefault("D_FOUR", "1")\nos.getenv(name)\n')
    assert sorted(n or "-" for n, _ in _reads(ast.parse(src))) == ["-", "A_ONE", "B_TWO", "C_THREE", "D_FOUR"]
