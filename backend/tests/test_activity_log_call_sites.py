"""create_activity_log is called after the change it records is committed,
and never commits or rolls back a caller's pending work."""

from __future__ import annotations
import ast
import uuid
from pathlib import Path
from sqlalchemy import select


_WRITES = {"add", "add_all", "delete", "flush", "merge"}
_SQL_WRITES = {"delete", "update", "insert", "sa_delete", "_sa_delete", "sa_update", "_sa_update", "_delete"}


def _is_db_write(call: ast.Call) -> bool:
    f = call.func
    if not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "db"):
        return False
    if f.attr in _WRITES:
        return True
    if f.attr == "execute" and call.args and isinstance(call.args[0], ast.Call):
        inner = call.args[0]
        while isinstance(inner.func, ast.Attribute) and isinstance(inner.func.value, ast.Call):
            inner = inner.func.value  # delete(X).where(...) -> delete(X)
        name = getattr(inner.func, "id", getattr(inner.func, "attr", None))
        return name in _SQL_WRITES
    return False


def test_no_call_site_logs_before_committing_its_writes():
    """A write between the function's last commit and the log call would be
    committed by the log (before), or left uncommitted (now). Either way the
    log belongs after the commit."""
    offenders = []
    files = list(Path("routers").glob("*.py")) + list(Path("utils").glob("*.py")) + list(Path("auth").glob("*.py"))
    for path in files:
        tree = ast.parse(path.read_text())
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls = sorted((n for n in ast.walk(fn) if isinstance(n, ast.Call)), key=lambda n: n.lineno)
            for log in (c for c in calls if getattr(c.func, "id", getattr(c.func, "attr", None)) == "create_activity_log"):
                commits = [c.lineno for c in calls if getattr(c.func, "attr", None) == "commit" and c.lineno < log.lineno]
                since = max(commits) if commits else fn.lineno
                writes = [c.lineno for c in calls if since < c.lineno < log.lineno and _is_db_write(c)]
                if writes:
                    offenders.append(f"{path}:{log.lineno} ({fn.name}) after uncommitted writes at {writes}")
    assert offenders == []


async def test_log_leaves_callers_pending_work_to_the_caller(db_session, monkeypatch):
    from models.discussion import ActivityLog
    from tests.factories import _make_engagement
    from utils.collaboration import create_activity_log
    eng = await _make_engagement(db_session)
    await db_session.commit()

    # Tests run automations inline on this session (conftest); in production
    # they run in the background on their own. Keep them out of the count.
    import utils.collaboration as collab

    async def _no_rules(*a, **k):
        return None
    monkeypatch.setattr(collab, "_evaluate_automations", _no_rules)

    commits = []
    real_commit = db_session.commit

    async def counting_commit():
        commits.append(1)
        return await real_commit()

    monkeypatch.setattr(db_session, "commit", counting_commit)
    eng.name = "renamed, not yet committed"
    await create_activity_log(db_session, engagement_id=eng.id, user_id=None, action="updated_engagement",
                              resource_type="engagement", resource_id=eng.id, resource_name="x")
    assert commits == []  # used to commit the rename along with the entry

    # With nothing pending it commits just its entry.
    await db_session.commit()
    commits.clear()
    await create_activity_log(db_session, engagement_id=eng.id, user_id=None, action="viewed",
                              resource_type="engagement", resource_id=eng.id, resource_name="x")
    assert commits == [1]
    logged = (await db_session.execute(select(ActivityLog.action).where(ActivityLog.resource_id == eng.id))).scalars().all()
    assert sorted(logged) == ["updated_engagement", "viewed"]


async def test_failed_log_keeps_callers_pending_work(db_session):
    from models.engagement import Engagement
    from tests.factories import _make_engagement
    from utils.collaboration import create_activity_log
    eng = await _make_engagement(db_session)
    await db_session.commit()

    eng.description = "pending edit"
    # resource_id is NOT NULL: the insert fails inside its savepoint.
    await create_activity_log(db_session, engagement_id=eng.id, user_id=None, action="x",
                              resource_type="engagement", resource_id=None)
    await db_session.commit()  # the caller's work still commits
    got = (await db_session.execute(select(Engagement.description).where(Engagement.id == eng.id))).scalar_one()
    assert got == "pending edit"


async def test_deleted_engagement_log_keeps_its_origin(client, db_session, make_user, authenticate_as):
    from models.discussion import ActivityLog
    from tests.factories import _make_engagement
    eng = await _make_engagement(db_session)
    eng_id = eng.id
    db_session.expunge_all()
    authenticate_as(await make_user(role="admin"))
    assert (await client.delete(f"/engagements/{eng_id}")).status_code == 204
    [row] = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "deleted_engagement", ActivityLog.resource_id == eng_id))).scalars().all()
    assert row.engagement_id is None and row.origin_engagement_id == eng_id


async def test_failed_delete_is_not_logged(client, db_session, make_user, authenticate_as, monkeypatch):
    """A delete that fails at commit leaves no 'deleted' audit entry."""
    from models.discussion import ActivityLog
    from tests.factories import _make_engagement
    from models.spray import SprayCampaign
    eng = await _make_engagement(db_session)
    camp = SprayCampaign(id=str(uuid.uuid4()), engagement_id=eng.id, name="c")
    db_session.add(camp)
    await db_session.flush()
    camp_id = camp.id
    db_session.expunge_all()
    authenticate_as(await make_user(role="admin"))

    real_commit = db_session.commit
    state = {"n": 0}

    async def failing_commit():
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("commit failed")
        return await real_commit()

    monkeypatch.setattr(db_session, "commit", failing_commit)
    try:
        await client.delete(f"/spray/campaigns/{camp_id}")
    except RuntimeError:
        pass
    monkeypatch.setattr(db_session, "commit", real_commit)
    await db_session.rollback()
    logged = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "deleted_spray", ActivityLog.resource_id == camp_id))).scalars().all()
    assert logged == []


def test_audit_actions_are_verb_resource():
    """Every logged action is ``<verb>_<resource>`` (``created_comment``,
    ``uploaded_evidence``), so the automation catalog, the feed buckets and
    the plugin events all read it the same way. Bare verbs (``uploaded``,
    ``commented``, ``created``) and ``asset_un-remediated`` were the outliers."""
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parent.parent
    bad = []
    for path in [*root.glob("routers/*.py"), *root.glob("utils/*.py"), *root.glob("plugins/**/*.py")]:
        text = path.read_text()
        calls = [text[i:i + 1500] for i in (m.end() for m in re.finditer(r"create_activity_log\(", text))]
        for m in (re.search(r'\baction=(f?)"([^"]+)"', c) for c in calls):
            if m is None:
                continue
            value = re.sub(r"\{[^}]+\}", "x", m.group(2)) if m.group(1) else m.group(2)
            if not re.fullmatch(r"[a-z]+_[a-z_]+", value):
                bad.append(f"{path.name}: {m.group(2)}")
    assert not bad, bad


#: create_activity_log sites whose resource_type the scan can't resolve to
#: strings, and what covers them below.
_PASSTHROUGH_TYPES = {
    ("chain_links.py", "body.source_type"): "CHAIN_NODE_TYPES",
    ("chain_links.py", "source.type"): "CHAIN_NODE_TYPES",
    ("audit_links.py", "subject_type"): "log_link_change's subject type (scanned at its call sites)",
    ("collab_fields.py", "resource_type"): "COLLAB_FIELDS",
}


def _resource_type_strings(tree, value, fn) -> tuple[set, list]:
    """The strings a create_activity_log ``resource_type=`` argument can
    take: a literal or ResourceType member; a module constant; a local
    variable (string literals in its assignments); a subscript ``x["k"]``
    (the module's dict literals' "k" values); a parameter (its default,
    plus what the enclosing function's callers pass by keyword, returned
    as a wrapper to resolve). Unresolvable: empty set."""
    from models.discussion import ResourceType

    def strings(node):
        return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}

    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return {value.value}, []
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id == "ResourceType":
        return {ResourceType[value.attr].value}, []
    if isinstance(value, ast.Subscript) and isinstance(value.slice, ast.Constant):
        key = value.slice.value
        pairs = [(k.value if isinstance(k, ast.Constant) else None, v) for d in ast.walk(tree)
                 if isinstance(d, ast.Dict) for k, v in zip(d.keys, d.values)]
        pairs += [(kw.arg, kw.value) for c in ast.walk(tree)
                  if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "dict" for kw in c.keywords]
        return {v.value for k, v in pairs
                if k == key and isinstance(v, ast.Constant) and isinstance(v.value, str)}, []
    if not isinstance(value, ast.Name):
        return set(), []
    name = value.id
    for stmt in tree.body:  # module constant
        if (isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in stmt.targets)
                and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)):
            return {stmt.value.value}, []
    if fn is None:
        return set(), []
    local = set()
    for a in ast.walk(fn):
        if isinstance(a, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in a.targets):
            local |= strings(a.value)
    if local:
        return local, []
    params = fn.args.args + fn.args.kwonlyargs
    defaults = dict(zip([p.arg for p in fn.args.args][::-1], fn.args.defaults[::-1]))
    defaults.update({p.arg: d for p, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults) if d is not None})
    if any(p.arg == name for p in params):
        found = {defaults[name].value} if isinstance(defaults.get(name), ast.Constant) else set()
        return found, [(fn.name, name)]
    return set(), []


def test_activity_resource_types_are_catalogued():
    """Every resource_type an activity-log call site writes is in
    models.discussion.ACTIVITY_RESOURCE_TYPES (the feed's type filter, view
    permissions and deep links key on it, so a new string must be added
    there on purpose). Covers ``resource_type=`` on create_activity_log
    (literals, constants, locals, ``k["resource_type"]`` lookups into the
    module's dicts, parameters through wrappers such as intel's ``_log``), the subject type passed to log_link_change, and the
    types the chain-link and live-field loggers pass through."""
    import pathlib
    from models.chain_link import CHAIN_NODE_TYPES
    from models.discussion import ACTIVITY_RESOURCE_TYPES, ResourceType
    from utils.collab_fields import COLLAB_FIELDS
    root = pathlib.Path(__file__).resolve().parent.parent
    seen: dict[str, str] = {}
    unresolved = []
    for path in [*root.glob("routers/*.py"), *root.glob("utils/**/*.py"), *root.glob("auth/*.py"),
                 *root.glob("plugins/**/*.py"), *root.glob("*.py")]:
        tree = ast.parse(path.read_text())
        # node → its innermost enclosing function (a nested def starts later,
        # so it overwrites its parent's entry)
        enclosing = {}
        for fn in sorted((f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))),
                         key=lambda f: f.lineno):
            for n in ast.walk(fn):
                if n is not fn:
                    enclosing[id(n)] = fn
        wrappers = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name == "create_activity_log":
                value = next((k.value for k in node.keywords if k.arg == "resource_type"), None)
                if value is None:
                    continue
                found, wrap = _resource_type_strings(tree, value, enclosing.get(id(node)))
                wrappers += wrap
                if not found and not wrap:
                    unresolved.append((path.name, ast.unparse(value), node.lineno))
                for t in found:
                    seen.setdefault(t, f"{path.name}:{node.lineno}")
            elif name == "log_link_change" and len(node.args) >= 4:
                value = node.args[3]
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    seen.setdefault(value.value, f"{path.name}:{node.lineno}")
                elif (isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name)
                      and value.value.id == "ResourceType"):
                    seen.setdefault(ResourceType[value.attr].value, f"{path.name}:{node.lineno}")
        for fname, param in wrappers:  # what each wrapper's callers pass
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == fname:
                    for k in node.keywords:
                        if k.arg == param and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                            seen.setdefault(k.value.value, f"{path.name}:{node.lineno}")
    assert len(seen) > 10  # the scan is finding call sites
    stray = [u for u in unresolved if (u[0], u[1]) not in _PASSTHROUGH_TYPES]
    assert not stray, f"resource_type the scan can't resolve; make it resolvable or list it in _PASSTHROUGH_TYPES: {stray}"
    # Chain edges are logged on the source item under its chain type.
    for t in CHAIN_NODE_TYPES:
        seen.setdefault(t, "CHAIN_NODE_TYPES")
    for t in COLLAB_FIELDS:
        seen.setdefault(t, "COLLAB_FIELDS")
    missing = {t: where for t, where in seen.items() if t not in ACTIVITY_RESOURCE_TYPES}
    assert not missing, missing
