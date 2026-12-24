"""Finding history across a client's engagements (docs/finding-history.md):
the rules a link must meet, who may see an older finding, the snapshot
reports print from, and the suggestions on a finding page.

Used by the request path (routers/finding_history.py, the report inputs)
and the engagement import, so the rule checks raise ``HistoryRuleError``
(a plain ValueError) for the caller to translate. Helpers don't commit.

Rules, all server-side:

- same client: both engagements have a client, and it is the same one, or
  (site setting ``tree``, the default) the same top-level client;
- the older finding's engagement started before the newer one's (start
  date, else created_at). No links within one engagement.

Visibility of an older finding (its title, number, engagement): the caller
holds finding_view and engagement_view on its engagement, and, when that
engagement belongs to another client of the tree than the newer one's, the
Clients rule (a client access grant, or a role / group that reads every
engagement).
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.engagement import Engagement
from models.finding import Finding
from models.permission import Permission

SCOPE_KEY = "FINDING_HISTORY_SCOPE"
SCOPE_TREE = "tree"
SCOPE_EXACT = "exact"
SCOPES = (SCOPE_TREE, SCOPE_EXACT)

#: Bounds: walking up the client tree, links on one finding, suggestions.
_MAX_TREE_DEPTH = 1000
MAX_LINKS_PER_FINDING = 50
MAX_SUGGESTIONS = 25
#: Earlier engagements and their findings considered for suggestions.
SUGGEST_ENGAGEMENTS = 50
SUGGEST_CANDIDATES = 2000

RELATION_LABELS = {
    "STILL_OPEN": "Still open",
    "REFOUND": "Re-found",
    "PARTIALLY_FIXED": "Partially fixed",
    "RELATED": "Related",
}
OUTCOME_LABELS = {"FIXED": "Fixed", "NOT_TESTED": "Not tested"}


class HistoryRuleError(ValueError):
    """A link or verification that breaks a rule. ``str()`` is the message."""


def _v(x):
    return getattr(x, "value", x)


# ── the site setting ───────────────────────────────────────────────────────

async def get_scope(db: AsyncSession) -> str:
    """``tree`` (default) or ``exact``. Robust to unset or garbage values."""
    from models.auth_settings import AuthSetting
    raw = (await db.execute(select(AuthSetting.value).where(AuthSetting.key == SCOPE_KEY))).scalar_one_or_none()
    val = str(raw or "").strip().lower()
    return val if val in SCOPES else SCOPE_TREE


# ── the client tree ────────────────────────────────────────────────────────

async def top_client_id(db: AsyncSession, client_id: Optional[str]) -> Optional[str]:
    """The top-level client above ``client_id`` (itself when it has no
    parent), walking ``parent_id`` up as routers/clients.py does, bounded
    and cycle-safe."""
    from models.client import Client
    if not client_id:
        return None
    seen = {client_id}
    current = client_id
    for _ in range(_MAX_TREE_DEPTH):
        parent = (await db.execute(select(Client.parent_id).where(Client.id == current))).scalar_one_or_none()
        if not parent or parent in seen:
            return current
        seen.add(parent)
        current = parent
    return current


async def client_family(db: AsyncSession, client_id: Optional[str], scope: Optional[str] = None) -> set[str]:
    """The clients whose engagements count as the same client's history:
    the client itself (``exact``), or every client under its top-level
    client (``tree``)."""
    if not client_id:
        return set()
    scope = scope or await get_scope(db)
    if scope == SCOPE_EXACT:
        return {client_id}
    from routers.clients import get_descendant_client_ids
    top = await top_client_id(db, client_id)
    return await get_descendant_client_ids(db, {top})


def engagement_start(e) -> Optional[datetime]:
    """When an engagement counts as having started: its start date, else
    when it was created."""
    return getattr(e, "start_date", None) or getattr(e, "created_at", None)


def is_earlier(older, newer) -> bool:
    a, b = engagement_start(older), engagement_start(newer)
    if a is None or b is None:
        return False
    return a < b


async def check_pair(db: AsyncSession, newer: Engagement, older: Engagement, scope: Optional[str] = None) -> None:
    """Raise HistoryRuleError unless a finding of ``older`` can be linked
    from (or verified in) ``newer``."""
    if newer.id == older.id:
        raise HistoryRuleError("Both findings are in the same engagement; use the retest results for that.")
    if not newer.client_id or not older.client_id:
        raise HistoryRuleError("Both engagements need a client to link findings across them.")
    if older.client_id != newer.client_id:
        family = await client_family(db, newer.client_id, scope)
        if older.client_id not in family:
            raise HistoryRuleError("The earlier finding belongs to another client.")
    if not is_earlier(older, newer):
        raise HistoryRuleError("The earlier finding's engagement must have started before this one.")


async def earlier_engagements(db: AsyncSession, engagement: Engagement, *, limit: Optional[int] = None,
                              scope: Optional[str] = None) -> list[Engagement]:
    """The client's engagements that started before ``engagement``, newest
    first (start date, else created_at)."""
    family = await client_family(db, engagement.client_id, scope)
    if not family:
        return []
    start = engagement_start(engagement)
    if start is None:
        return []
    started = func.coalesce(Engagement.start_date, Engagement.created_at)
    q = (select(Engagement).where(Engagement.client_id.in_(family), Engagement.id != engagement.id, started < start)
         .order_by(started.desc(), Engagement.id))
    if limit:
        q = q.limit(limit)
    return list((await db.execute(q)).scalars().all())


# ── visibility ─────────────────────────────────────────────────────────────

async def viewable_engagement_ids(db: AsyncSession, user, engagements: Iterable, newer_client_id: Optional[str]) -> set:
    """The ids among ``engagements`` (rows with ``id`` and ``client_id``)
    whose findings the caller may see named: finding_view and
    engagement_view there, and the Clients rule for an engagement of another
    client than ``newer_client_id``."""
    from auth.rbac import scope_filter
    engs = {e.id: e for e in engagements if e is not None}
    if not engs:
        return set()
    q = select(Engagement.id).where(Engagement.id.in_(list(engs)))
    for perm in (Permission.FINDING_VIEW, Permission.ENGAGEMENT_VIEW):
        clause = scope_filter(user, Engagement.id, perm)
        if clause is not None:
            q = q.where(clause)
    ok = set((await db.execute(q)).scalars().all())
    others = {engs[i].client_id for i in ok if engs[i].client_id != newer_client_id}
    if others:
        from routers.clients import get_accessible_client_ids, sees_every_client
        if not await sees_every_client(user, db):
            allowed = await get_accessible_client_ids(user.id, db)
            ok = {i for i in ok if engs[i].client_id == newer_client_id or engs[i].client_id in allowed}
    return ok


# ── the snapshot reports print from ───────────────────────────────────────

def ref_of(finding, engagement) -> Optional[str]:
    """The older finding's permanent report number ("F04"), or None when no
    issued report numbered it."""
    from utils.reports.content import finding_ref, ref_width
    n = getattr(finding, "report_number", None)
    if not n:
        return None
    return finding_ref(n, ref_width([n, getattr(engagement, "last_report_number", None) or 0]))


def snapshot(finding, engagement) -> dict:
    """The ``prev_*`` columns for a link or verification to ``finding``."""
    level = finding.classification_level or getattr(engagement, "default_classification_level", None)
    suffix = (finding.classification_suffix if finding.classification_level
              else getattr(engagement, "default_classification_suffix", None))
    return {
        "prev_engagement_id": engagement.id,
        "prev_engagement_name": (engagement.name or "")[:255],
        "prev_engagement_date": engagement_start(engagement),
        "prev_report_number": ref_of(finding, engagement),
        "prev_title": (finding.title or "")[:500],
        "prev_severity": str(_v(finding.severity) or "").upper() or None,
        "prev_classification_level": level,
        "prev_classification_suffix": suffix,
    }


def month_year(d) -> str:
    return d.strftime("%B %Y") if d else ""


def report_line(relation: str, ref: Optional[str], engagement_name: Optional[str], when) -> str:
    """The line a report prints under a linked finding, from the snapshot:
    "Previously reported as F04 in Q2 External Test (June 2026): still open."
    Never the older finding's title (it may be marked higher than the
    newer finding, whose mark the line carries)."""
    where = (engagement_name or "an earlier engagement").strip()
    if when:
        where += f" ({month_year(when)})"
    as_ref = f" as {ref}" if ref else ""
    if relation == "RELATED":
        return f"Related to {ref + ' in ' if ref else 'a finding in '}{where}."
    tail = {"STILL_OPEN": "still open", "REFOUND": "fixed since, found again",
            "PARTIALLY_FIXED": "partially fixed"}.get(relation, "still open")
    return f"Previously reported{as_ref} in {where}: {tail}."


# ── suggestions ────────────────────────────────────────────────────────────

_STOP = frozenset("a an and are as at be by for from in into is it of on or the to via was with without".split())
_TOKEN = re.compile(r"[a-z0-9]+")


def title_tokens(title: Optional[str]) -> set[str]:
    from utils.client_analytics import normalise_title
    return {t for t in _TOKEN.findall(normalise_title(title)) if t not in _STOP and (len(t) > 1 or t.isdigit())}


def title_similarity(a: Optional[str], b: Optional[str]) -> float:
    """0..1: 1 for the same normalised title, else the token overlap
    (Dice coefficient over content words). pg_trgm is not enabled, so this
    runs in Python over a bounded candidate set."""
    from utils.client_analytics import normalise_title
    na, nb = normalise_title(a), normalise_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return 0.0
    return 2 * len(ta & tb) / (len(ta) + len(tb))


#: Points per signal. A shared template outranks any title; a title match
#: outranks assets alone.
W_TEMPLATE = 100.0
W_TITLE = 60.0
W_ASSET = 10.0
MIN_TITLE = 0.5


def score_candidate(*, same_template: bool, similarity: float, shared_assets: int) -> tuple[float, list[str]]:
    score, why = 0.0, []
    if same_template:
        score += W_TEMPLATE
        why.append("template")
    if similarity >= MIN_TITLE:
        score += W_TITLE * similarity
        why.append("title")
    if shared_assets:
        score += W_ASSET * min(shared_assets, 3)
        why.append("assets")
    return score, why


async def suggest(db: AsyncSession, user, engagement: Engagement, *, title: Optional[str],
                  template_id: Optional[str], asset_keys: Iterable[str], exclude_ids: Iterable[str] = (),
                  limit: int = 10) -> list[dict]:
    """Ranked findings of the client's earlier engagements that look like
    this one (docs/finding-history.md): same source template, same or
    similar title, shared affected assets. Only engagements whose findings
    the caller may see; excluded statuses (Withdrawn) left out. Bounded:
    the newest SUGGEST_ENGAGEMENTS earlier engagements, SUGGEST_CANDIDATES
    findings by title, plus the template and asset matches (indexed)."""
    from models.asset import Asset
    from models.associations import FindingAsset
    from utils.asset_identity import host_key_sql
    from utils import status_roles

    limit = max(1, min(int(limit or 10), MAX_SUGGESTIONS))
    engs = await earlier_engagements(db, engagement, limit=SUGGEST_ENGAGEMENTS)
    visible = await viewable_engagement_ids(db, user, engs, engagement.client_id)
    engs = [e for e in engs if e.id in visible]
    if not engs:
        return []
    by_id = {e.id: e for e in engs}
    eng_ids = list(by_id)
    statuses = await status_roles.finding_statuses(db)
    excluded = sorted(statuses.excluded)
    exclude = set(exclude_ids or ())

    cols = (Finding.id, Finding.title, Finding.severity, Finding.status, Finding.source_template_id,
            Finding.engagement_id, Finding.report_number)
    base = select(*cols).where(Finding.engagement_id.in_(eng_ids))
    if excluded:
        base = base.where(Finding.status.not_in(excluded))
    rows = {r.id: r for r in (await db.execute(
        base.order_by(Finding.created_at.desc(), Finding.id).limit(SUGGEST_CANDIDATES))).all()}
    if template_id:
        for r in (await db.execute(base.where(Finding.source_template_id == template_id).limit(200))).all():
            rows.setdefault(r.id, r)

    keys = sorted({k for k in asset_keys if k})[:100]
    shared: dict[str, int] = {}
    if keys:
        q = (select(FindingAsset.finding_id, func.count(func.distinct(Asset.id)))
             .join(Asset, Asset.id == FindingAsset.asset_id)
             .join(Finding, Finding.id == FindingAsset.finding_id)
             .where(Asset.engagement_id.in_(eng_ids), host_key_sql(Asset.identifier).in_(keys))
             .group_by(FindingAsset.finding_id).limit(500))
        shared = dict((await db.execute(q)).all())
        missing = [fid for fid in shared if fid not in rows]
        if missing:
            for r in (await db.execute(base.where(Finding.id.in_(missing)))).all():
                rows.setdefault(r.id, r)

    scored = []
    for r in rows.values():
        if r.id in exclude:
            continue
        s, why = score_candidate(same_template=bool(template_id) and r.source_template_id == template_id,
                                 similarity=title_similarity(title, r.title), shared_assets=shared.get(r.id, 0))
        if s <= 0:
            continue
        e = by_id[r.engagement_id]
        scored.append((s, engagement_start(e) or datetime.min, r, e, why))
    scored.sort(key=lambda x: (-x[0], -(x[1].timestamp() if x[1] != datetime.min else 0), x[2].id))
    out = []
    for s, _when, r, e, why in scored[:limit]:
        resolved = _v(r.status) in statuses.resolved
        out.append({
            "previous_finding_id": r.id, "title": r.title, "severity": str(_v(r.severity)),
            "status": _v(r.status), "status_label": statuses.label(_v(r.status)),
            "report_number": ref_of(r, e), "engagement_id": e.id, "engagement_name": e.name,
            "engagement_start": engagement_start(e), "score": round(s, 1), "reasons": why,
            # A finding fixed there and found again here is a regression.
            "suggested_relation": "REFOUND" if resolved else "STILL_OPEN",
        })
    return out


async def search(db: AsyncSession, user, engagement: Engagement, q: str, *, exclude_ids: Iterable[str] = (),
                 limit: int = 10) -> list[dict]:
    """Manual linking: findings of the client's earlier engagements (that
    the caller may see) whose title or report number matches ``q``, newest
    engagement first. Same shape as ``suggest``."""
    from utils import listing, status_roles
    term = (q or "").strip()
    if not term:
        return []
    engs = await earlier_engagements(db, engagement, limit=SUGGEST_ENGAGEMENTS)
    visible = await viewable_engagement_ids(db, user, engs, engagement.client_id)
    by_id = {e.id: e for e in engs if e.id in visible}
    if not by_id:
        return []
    statuses = await status_roles.finding_statuses(db)
    cond = listing.search_clause(term, [Finding.title])
    m = re.fullmatch(r"[fF]0*(\d{1,6})", term)
    if m:
        from sqlalchemy import or_
        cond = or_(cond, Finding.report_number == int(m.group(1)))
    qy = select(Finding).where(Finding.engagement_id.in_(list(by_id)), cond)
    if statuses.excluded:
        qy = qy.where(Finding.status.not_in(sorted(statuses.excluded)))
    exclude = set(exclude_ids or ())
    started = func.coalesce(Engagement.start_date, Engagement.created_at)
    rows = (await db.execute(qy.join(Engagement, Engagement.id == Finding.engagement_id)
                             .order_by(started.desc(), Finding.created_at.desc(), Finding.id)
                             .limit(max(1, min(limit, MAX_SUGGESTIONS)) + len(exclude)))).scalars().all()
    out = []
    for r in rows:
        if r.id in exclude:
            continue
        e = by_id[r.engagement_id]
        resolved = _v(r.status) in statuses.resolved
        out.append({
            "previous_finding_id": r.id, "title": r.title, "severity": str(_v(r.severity)),
            "status": _v(r.status), "status_label": statuses.label(_v(r.status)),
            "report_number": ref_of(r, e), "engagement_id": e.id, "engagement_name": e.name,
            "engagement_start": engagement_start(e), "score": 0.0, "reasons": [],
            "suggested_relation": "REFOUND" if resolved else "STILL_OPEN",
        })
    return out[:limit]


async def asset_keys_of(db: AsyncSession, finding_id: str) -> list[str]:
    from models.asset import Asset
    from models.associations import FindingAsset
    from utils.asset_identity import host_key
    rows = (await db.execute(select(Asset.identifier).join(FindingAsset, FindingAsset.asset_id == Asset.id)
                             .where(FindingAsset.finding_id == finding_id).limit(100))).scalars().all()
    return [host_key(r) for r in rows if r]
