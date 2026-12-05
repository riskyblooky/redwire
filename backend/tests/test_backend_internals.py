"""Backend internals kept to one shape: live events, spawned tasks, config."""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


async def test_live_events_carry_type_and_actor(monkeypatch):
    from types import SimpleNamespace
    from utils import collaboration
    sent = []

    async def capture(rtype, rid, payload, **kw):
        sent.append((rtype, rid, payload))
    monkeypatch.setattr(collaboration.manager, "broadcast_to_resource", capture)
    await collaboration.broadcast_live("engagement", "e1", "note_created",
                                       SimpleNamespace(id="u1", username="alice"), note_id="n1")
    await collaboration.broadcast_live("dashboard", "global", "infra_updated")
    assert sent == [
        ("engagement", "e1", {"type": "note_created", "actor_id": "u1", "actor_username": "alice", "note_id": "n1"}),
        ("dashboard", "global", {"type": "infra_updated", "actor_id": None, "actor_username": None}),
    ]

    async def boom(*a, **k):
        raise RuntimeError("redis down")
    monkeypatch.setattr(collaboration.manager, "broadcast_to_resource", boom)
    await collaboration.broadcast_live("engagement", "e1", "note_deleted")  # never raises


def test_routers_broadcast_through_broadcast_live():
    """Live nudges go through utils.collaboration.broadcast_live, so every
    event has one shape and a failed broadcast never fails the request. Only
    the WebSocket router itself (presence, cursors) talks to the manager."""
    bad = [p.name for p in [*ROOT.glob("routers/*.py"), *ROOT.glob("plugins/**/*.py")]
           if p.name != "websocket.py" and "manager.broadcast_to_resource(" in p.read_text()]
    assert not bad, bad
    names = set()
    for p in [*ROOT.glob("routers/*.py"), *ROOT.glob("utils/*.py")]:
        names |= set(re.findall(r'broadcast_live\(\s*[^,]+,\s*[^,]+,\s*"([a-z_]+)"', p.read_text()))
    assert names and all(re.fullmatch(r"[a-z_]+_(created|updated|deleted|changed|saved|pinned|unpinned|activated)", n)
                         for n in names), names


def test_totp_seed_goes_through_the_model():
    """The seed is encrypted and decrypted by User.totp_secret_plain only;
    ciphertext that won't decrypt reads as None while totp_secret stays set,
    so a login path that checks ``totp_secret`` still refuses."""
    from models.user import User
    u = User()
    u.totp_secret_plain = "JBSWY3DPEHPK3PXP"
    assert u.totp_secret and u.totp_secret != "JBSWY3DPEHPK3PXP"
    assert u.totp_secret_plain == "JBSWY3DPEHPK3PXP"
    u.totp_secret = "gAAAAABnot-a-valid-token"
    assert u.totp_secret and u.totp_secret_plain is None
    u.totp_secret_plain = None
    assert u.totp_secret is None

    allowed = {"crypto.py", "user.py", "totp_field_migration.py", "rotate_encryption_keys.py"}
    bad = [p.name for p in ROOT.rglob("*.py")
           if "tests" not in p.parts and "alembic" not in p.parts and p.name not in allowed
           and re.search(r"\b(en|de)crypt_totp_secret\(", p.read_text())]
    assert not bad, bad


def test_config_reads_at_call_time(monkeypatch):
    import config
    import rate_limit
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("RATE_LIMIT_STORAGE_URI", raising=False)
    assert config.redis_url() == "redis://localhost:6379/0" and rate_limit._storage_uri() == "memory://"
    monkeypatch.setenv("REDIS_URL", "redis://r:6379/1")
    assert config.redis_url() == rate_limit._storage_uri() == "redis://r:6379/1"
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    assert config.sync_database_url() == "postgresql://u:p@h/db"
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert config.cors_origins() == ["http://localhost:3000", "https://localhost:8443"]
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example")
    assert config.cors_origins() == ["https://a.example", "https://b.example"]
    monkeypatch.setenv("AUTOMATION_EMAIL_DOMAIN_ALLOWLIST", ",")
    assert config.email_domain_allowlist() == set()  # set but empty: nothing allowed
    monkeypatch.setenv("AUTOMATION_EMAIL_DOMAIN_ALLOWLIST", " ")
    assert config.email_domain_allowlist() is None


def test_env_vars_with_shared_defaults_are_read_in_config():
    names = ("REDIS_URL", "DATABASE_URL", "BACKEND_URL", "CORS_ORIGINS", "ADMIN_USERNAME",
             "AUTOMATION_EMAIL_DOMAIN_ALLOWLIST")
    bad = []
    for p in ROOT.rglob("*.py"):
        if "tests" in p.parts or "alembic" in p.parts or p.name in ("config.py", "rotate_encryption_keys.py"):
            continue
        for n in names:
            if re.search(rf"(getenv|environ\.get|environ\[)\(?[\"']{n}[\"']", p.read_text()):
                bad.append(f"{p.name}: {n}")
    assert not bad, bad


def test_admin_guide_copies_match():
    """backend/help/admin.md (served in-app) and docs/ADMIN_GUIDE.md are the
    same document; they drifted apart once, so edit one and copy it."""
    import pytest
    guide = ROOT.parent / "docs" / "ADMIN_GUIDE.md"
    if not guide.exists():  # the backend image ships without docs/
        pytest.skip("docs/ not present")
    assert (ROOT / "help" / "admin.md").read_text() == guide.read_text()


def test_test_modules_dont_import_each_other():
    """Shared helpers live in tests/factories.py, report_factories.py,
    transfer_factories.py, samples.py or ws_fakes.py; a test module never
    imports from another test module (that couples suites to each other's
    files and has produced circular imports)."""
    import ast
    from pathlib import Path

    bad = []
    for path in Path(__file__).parent.glob("test_*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and re.match(r"(tests\.)?test_", node.module or ""):
                bad.append(f"{path.name}: from {node.module}")
    assert not bad, bad


def test_test_files_are_named_for_what_they_cover():
    """Name a test file after the behaviour it covers, not the advisory,
    release or review round that produced it (GHSA ids, 1_9_8, review_...)."""
    from pathlib import Path

    pattern = re.compile(
        r"_\d+_\d+_\d+"                               # release numbers
        r"|^test_(review|followups?|rollup)_"           # review rounds
        r"|_(rollup|followups?|fixes|phase\d+)\b"
        r"|^test_[0-9a-z]{4}_(cluster|deferred|rollup)" # advisory ids
    )
    bad = sorted(p.name for p in Path(__file__).parent.glob("test_*.py") if pattern.search(p.stem))
    assert not bad, bad


def test_no_silent_broad_excepts():
    """A broad ``except`` (bare / Exception / BaseException) must log,
    re-raise or use the exception — or say why silence is right with a
    ``# silent: <reason>`` comment on the except line. Narrow excepts
    (ValueError, OSError, ...) are deliberate fallbacks and aren't checked.
    About 60 handlers used to swallow failures with no trace."""
    import ast
    log_calls = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}

    def handled(h: ast.ExceptHandler) -> bool:
        for n in ast.walk(ast.Module(body=h.body, type_ignores=[])):
            if isinstance(n, ast.Raise):
                return True
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in log_calls:
                return True
            if h.name and isinstance(n, ast.Name) and n.id == h.name:
                return True
        return False

    bad = []
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith(("tests/", "alembic/")) or "__pycache__" in rel:
            continue
        src = p.read_text()
        lines = src.split("\n")
        for n in ast.walk(ast.parse(src)):
            if not isinstance(n, ast.ExceptHandler):
                continue
            broad = n.type is None or (isinstance(n.type, ast.Name) and n.type.id in ("Exception", "BaseException"))
            if broad and not handled(n) and "# silent:" not in lines[n.lineno - 1]:
                bad.append(f"{rel}:{n.lineno}")
    assert not bad, f"broad except swallows silently (log it, narrow it, or add '# silent: <why>'): {bad}"


def test_committing_helpers_say_so():
    """Helpers (utils/, auth/, models/) leave the commit to the caller
    unless their docstring says otherwise (database.get_db). One that
    calls ``.commit()`` without saying "commit" breaks a caller that
    expected to roll back or batch its own writes."""
    import ast
    bad = []
    for d in ("utils", "auth", "models"):
        for p in sorted((ROOT / d).rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            tree = ast.parse(p.read_text())
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                own = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                       and isinstance(n.func, ast.Attribute) and n.func.attr == "commit"]
                if not own:
                    continue
                # A nested function that commits is checked on its own.
                nested = {id(c) for inner in fn.body for sub in ast.walk(inner)
                          if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                          for c in ast.walk(sub)}
                if all(id(c) in nested for c in own):
                    continue
                if "commit" not in (ast.get_docstring(fn) or "").lower():
                    bad.append(f"{p.relative_to(ROOT).as_posix()}:{fn.lineno} {fn.name}")
    assert not bad, f"helpers that commit without saying so in their docstring: {bad}"


def test_collection_relationships_never_lazy_load():
    """Every collection relationship is lazy="raise" (or eager), so a code
    path that forgot its selectinload fails loudly in tests instead of with
    MissingGreenlet in an async handler - or N+1 queries in a sync one."""
    import main  # noqa: F401 - registers every model
    from database import Base

    ok = {"raise", "raise_on_sql", "selectin", "joined", "noload", "write_only"}
    lazy = sorted(
        f"{m.class_.__name__}.{r.key} (lazy={r.lazy})"
        for m in Base.registry.mappers for r in m.relationships
        if r.uselist and r.lazy not in ok
    )
    assert not lazy, "collection relationships without lazy=\"raise\": " + ", ".join(lazy)


def test_json_is_not_stored_in_text_columns():
    """Structured values use JSON columns; no json.dumps into a model column."""
    root = pathlib.Path(__file__).resolve().parents[1]
    offenders = []
    for p in sorted((root / "routers").rglob("*.py")) + sorted((root / "utils").rglob("*.py")):
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if re.search(r"\b(port_ids|positions)\s*=\s*json\.dumps\(", line):
                offenders.append(f"{p.relative_to(root)}:{n}")
    assert not offenders, offenders


def test_spray_campaign_status_is_uppercase():
    """Enum-like strings are UPPERCASE (CLAUDE.md); older archives carry
    lowercase spray statuses, which the model normalises on write."""
    from models.spray import SprayCampaign

    assert SprayCampaign(status="imported").status == "IMPORTED"
    assert SprayCampaign(status="MANUAL").status == "MANUAL"


def test_version_has_one_source():
    """backend/version.py is the only version string; the frontend and the
    MCP server take theirs from the backend at runtime."""
    import json
    root = pathlib.Path(__file__).resolve().parents[2]
    pkg = root / "frontend" / "package.json"
    if not pkg.exists():  # the dev container mounts backend/ only
        import pytest
        pytest.skip("frontend/ not mounted")
    assert "version" not in json.loads(pkg.read_text())
