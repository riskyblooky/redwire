"""Per-client analytics: remediation, a calendar trend, detection coverage,
recurring findings and repeat findings from the finding links (GET
/clients/{id}/analytics).

Aggregates (remediation, monthly trend, detection) cover every engagement of
the client, under the client visibility rule the other /clients/{id}/*
endpoints use. Recurring findings name findings and engagements, so they
only come from engagements where the caller holds finding_view and
engagement_view (auth.rbac.scope_filter, the list form of the per-record
gates).

Definitions (utils/status_roles):
- counted: every finding whose status isn't *excluded* (Withdrawn);
- open: counted and not *resolved*;
- remediation rate: *fixed* (Closed – Fixed) ÷ counted;
- MTTR: closed_at - created_at over fixed findings;
- ageing: days since created_at, open findings only.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Iterable, Optional

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.engagement import Engagement
from models.finding import Finding, Severity
from models.permission import Permission
from models.testcase import TestCase
from utils import status_roles
from utils.timeutil import utcnow

SEVERITIES: tuple[str, ...] = tuple(s.value for s in Severity)  # CRITICAL first
_SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}

#: Open-finding age buckets: key, label, lower bound (days, inclusive),
#: upper bound (exclusive; None = open-ended).
AGE_BUCKETS: tuple[tuple[str, str, int, Optional[int]], ...] = (
    ("lt_30", "< 30 days", 0, 30),
    ("30_90", "30–90 days", 30, 90),
    ("90_180", "90–180 days", 90, 180),
    ("gt_180", "> 180 days", 180, None),
)

#: Longest monthly series served (ten years).
MAX_MONTHS = 120
#: Most recurring-finding groups returned (most relevant first).
MAX_RECURRING = 200

DETECTION_OUTCOMES = ("detected", "partial", "missed", "not_assessed")

# A trailing "(#24)", "[3]", "(2)" or "#24": numbering added when the same
# issue is written up more than once. A bare trailing number is kept
# ("Windows 10" is part of the title).
_TRAILING_NUMBER = re.compile(r"\s*(?:\(\s*#?\s*\d+\s*\)|\[\s*#?\s*\d+\s*\]|#\s*\d+)\s*$")
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)


def normalise_title(title: Optional[str]) -> str:
    """Lowercase, trailing numbering stripped, punctuation and whitespace
    collapsed to single spaces."""
    t = (title or "").strip().lower()
    prev = None
    while prev != t:
        prev, t = t, _TRAILING_NUMBER.sub("", t)
    return " ".join(_NON_WORD.sub(" ", t).split())


def _days(delta) -> float:
    return max(delta.total_seconds(), 0.0) / 86400.0


def _sev(v) -> str:
    return getattr(v, "value", v) or "INFO"


def _rate(num: int, den: int) -> Optional[float]:
    return round(num / den * 100, 1) if den else None


def _mean(xs: list[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 2) if xs else None


def _month_index(dt: datetime, y0: int, m0: int) -> int:
    return (dt.year - y0) * 12 + (dt.month - m0)


def default_range(today: Optional[date] = None) -> tuple[date, date]:
    """The last twelve calendar months, this one included."""
    today = today or utcnow().date()
    y, m = today.year, today.month - 11
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1), today


def month_starts(start: date, end: date) -> list[date]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(date(y, m, 1))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def monthly_series(rows: Iterable, start: date, end: date, statuses) -> list[dict]:
    """Opened / closed per month and the open backlog at each month end.

    ``rows``: (severity, status, created_at, closed_at). A finding counts
    in the backlog from the month it was created until the month it was
    closed (closed_at); excluded findings count nowhere. A finding reopened
    since has no closed_at, so its earlier closure isn't drawn."""
    months = month_starts(start, end)
    n = len(months)
    y0, m0 = months[0].year, months[0].month
    opened = [0] * n
    closed = [0] * n
    diff = [0] * (n + 1)
    diff_ch = [0] * (n + 1)
    for sev, st, created_at, closed_at in rows:
        if st in statuses.excluded or created_at is None:
            continue
        ci = _month_index(created_at, y0, m0)
        if ci >= n:
            continue  # created after the range
        crit = _sev(sev) in ("CRITICAL", "HIGH")
        if ci >= 0:
            opened[ci] += 1
        start_i = max(ci, 0)
        end_i = None
        if st in statuses.resolved and closed_at is None:
            continue  # resolved, but when is unknown: out of the backlog
        if closed_at is not None and st in statuses.resolved:
            ki = _month_index(closed_at, y0, m0)
            if 0 <= ki < n:
                closed[ki] += 1
            end_i = max(ki, 0)
            if end_i <= start_i:
                continue  # closed before (or in) the month it entered the range
            end_i = min(end_i, n)
        diff[start_i] += 1
        if crit:
            diff_ch[start_i] += 1
        if end_i is not None:
            diff[end_i] -= 1
            if crit:
                diff_ch[end_i] -= 1

    series, backlog, backlog_ch = [], 0, 0
    for i, m in enumerate(months):
        backlog += diff[i]
        backlog_ch += diff_ch[i]
        series.append({
            "month": m.strftime("%Y-%m"),
            "opened": opened[i],
            "closed": closed[i],
            "backlog": backlog,
            "critical_high_backlog": backlog_ch,
            "critical_high_share": _rate(backlog_ch, backlog),
        })
    return series


def remediation(rows: Iterable, statuses, engagements: list, *, now: Optional[datetime] = None) -> dict:
    """``rows``: (engagement_id, severity, status, created_at, closed_at)."""
    now = now or utcnow()
    counted = fixed = resolved = 0
    mttr_all: list[float] = []
    mttr_sev: dict[str, list[float]] = {s: [] for s in SEVERITIES}
    ageing = {key: {s: 0 for s in SEVERITIES} for key, *_ in AGE_BUCKETS}
    per_eng: dict[str, dict] = {e.id: {"counted": 0, "fixed": 0, "resolved": 0, "mttr": []} for e in engagements}

    for eng_id, sev, st, created_at, closed_at in rows:
        if st in statuses.excluded:
            continue
        sev = _sev(sev)
        e = per_eng.setdefault(eng_id, {"counted": 0, "fixed": 0, "resolved": 0, "mttr": []})
        counted += 1
        e["counted"] += 1
        if st in statuses.resolved:
            resolved += 1
            e["resolved"] += 1
        else:
            age = _days(now - created_at) if created_at else 0.0
            for key, _label, lo, hi in AGE_BUCKETS:
                if age >= lo and (hi is None or age < hi):
                    ageing[key][sev] = ageing[key].get(sev, 0) + 1
                    break
        if st in statuses.fixed:
            fixed += 1
            e["fixed"] += 1
            if closed_at is not None and created_at is not None:
                d = _days(closed_at - created_at)
                mttr_all.append(d)
                mttr_sev.setdefault(sev, []).append(d)
                e["mttr"].append(d)

    return {
        "counted": counted,
        "fixed": fixed,
        "resolved": resolved,
        "open": counted - resolved,
        "remediation_rate": _rate(fixed, counted),
        "mttr_days": _mean(mttr_all),
        "mttr_by_severity": [
            {"severity": s, "mttr_days": _mean(mttr_sev.get(s, [])), "count": len(mttr_sev.get(s, []))}
            for s in SEVERITIES
        ],
        "ageing": [
            {"bucket": key, "label": label, "by_severity": ageing[key], "total": sum(ageing[key].values())}
            for key, label, *_ in AGE_BUCKETS
        ],
        "per_engagement": [
            {
                "engagement_id": e.id,
                "name": e.name,
                "start_date": e.start_date,
                "counted": per_eng[e.id]["counted"],
                "fixed": per_eng[e.id]["fixed"],
                "resolved": per_eng[e.id]["resolved"],
                "remediation_rate": _rate(per_eng[e.id]["fixed"], per_eng[e.id]["counted"]),
                "mttr_days": _mean(per_eng[e.id]["mttr"]),
            }
            for e in engagements
        ],
    }


def detection(rows: Iterable, results, engagements: list) -> dict:
    """``rows``: (engagement_id, detection_result, total, executed)."""
    per: dict[str, dict] = {e.id: {"total": 0, "executed": 0, **{o: 0 for o in DETECTION_OUTCOMES}}
                            for e in engagements}
    for eng_id, key, total, executed in rows:
        b = per.setdefault(eng_id, {"total": 0, "executed": 0, **{o: 0 for o in DETECTION_OUTCOMES}})
        b["total"] += total
        b["executed"] += executed
        b[results.outcome(key)] += total

    def block(b):
        assessed = b["detected"] + b["partial"] + b["missed"]
        return {**{k: b[k] for k in ("total", "executed", *DETECTION_OUTCOMES)},
                "assessed": assessed, "detection_rate": _rate(b["detected"], assessed)}

    overall = {"total": 0, "executed": 0, **{o: 0 for o in DETECTION_OUTCOMES}}
    for b in per.values():
        for k in overall:
            overall[k] += b[k]
    return {
        "engagements": [
            {"engagement_id": e.id, "name": e.name, "start_date": e.start_date, **block(per[e.id])}
            for e in engagements
        ],
        "overall": block(overall),
    }


def recurring(rows: Iterable, statuses, engagements_by_id: dict) -> tuple[list[dict], int]:
    """Findings seen in two or more engagements: grouped by the template they
    were made from, else by normalised title. ``rows``: (title, severity,
    status, engagement_id, source_template_id). Returns (groups, total)."""
    groups: dict[str, dict] = {}
    for title, sev, st, eng_id, template_id in rows:
        if st in statuses.excluded or eng_id not in engagements_by_id:
            continue
        key = f"template:{template_id}" if template_id else f"title:{normalise_title(title)}"
        if key == "title:":
            continue
        g = groups.setdefault(key, {"template_id": template_id, "findings": []})
        g["findings"].append((title, _sev(sev), st, eng_id))

    def eng_order(eid):
        e = engagements_by_id[eid]
        return (e.start_date or e.created_at or datetime.min, e.created_at or datetime.min, e.id)

    out = []
    for key, g in groups.items():
        by_eng: dict[str, list] = {}
        for f in g["findings"]:
            by_eng.setdefault(f[3], []).append(f)
        if len(by_eng) < 2:
            continue
        ordered = sorted(by_eng, key=eng_order)
        engs = []
        for eid in ordered:
            fs = by_eng[eid]
            # One finding stands for the engagement: an open one if any.
            open_fs = [f for f in fs if f[2] not in statuses.resolved]
            pick = open_fs[0] if open_fs else fs[0]
            e = engagements_by_id[eid]
            engs.append({
                "engagement_id": eid,
                "name": e.name,
                "start_date": e.start_date,
                "status": pick[2],
                "status_label": statuses.label(pick[2]),
                "open": bool(open_fs),
                "finding_count": len(fs),
            })
        latest_title = by_eng[ordered[-1]][0][0]
        severity = min((f[1] for f in g["findings"]), key=lambda s: _SEV_RANK.get(s, len(SEVERITIES)))
        out.append({
            "key": key,
            "group_by": "template" if g["template_id"] else "title",
            "template_id": g["template_id"],
            "title": latest_title,
            "severity": severity,
            "engagement_count": len(engs),
            "still_open": engs[-1]["open"],
            "engagements": engs,
        })
    out.sort(key=lambda r: (not r["still_open"], -r["engagement_count"],
                            _SEV_RANK.get(r["severity"], 99), r["title"].lower()))
    return out[:MAX_RECURRING], len(out)


#: Link relations that mean "the same issue again" (a chain); Related is
#: counted but chains nothing.
_CHAIN_RELATIONS = ("STILL_OPEN", "REFOUND", "PARTIALLY_FIXED")


def repeat_chains(links: Iterable, findings: dict, engagements_by_id: dict, visible: set, statuses) -> tuple[list, int]:
    """Chains of linked findings (docs/finding-history.md): findings joined
    by still open / re-found / partially fixed links, in engagement order.

    ``links``: (finding_id, previous_finding_id, relation). ``findings``:
    id → (title, severity, status, engagement_id, report_number).
    ``visible``: engagement ids whose findings the caller may see named; a
    chain lists only those and says how many engagements it hides. A chain
    with nothing visible is left out. Returns (chains, total)."""
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    rel_of: dict = {}
    for newer, older, rel in links:
        if rel not in _CHAIN_RELATIONS or newer not in findings or older not in findings:
            continue
        parent[find(newer)] = find(older)
        rel_of.setdefault(newer, rel)
    groups: dict = {}
    for fid in list(parent):
        groups.setdefault(find(fid), []).append(fid)

    def order(fid):
        e = engagements_by_id[findings[fid][3]]
        return (e.start_date or e.created_at or datetime.min, e.created_at or datetime.min, e.id, fid)

    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=order)
        shown = [m for m in members if findings[m][3] in visible]
        if not shown:
            continue
        hidden = len({findings[m][3] for m in members} - {findings[m][3] for m in shown})
        entries = []
        for m in shown:
            title, sev, st, eid, num = findings[m]
            e = engagements_by_id[eid]
            entries.append({
                "engagement_id": eid, "name": e.name, "start_date": e.start_date, "finding_id": m,
                "title": title, "report_number": f"F{num:02d}" if num else None,
                "severity": _sev(sev), "status": st, "status_label": statuses.label(st),
                "open": st not in statuses.resolved, "relation": rel_of.get(m),
            })
        last = entries[-1]
        out.append({
            "key": min(members), "title": last["title"], "severity": last["severity"],
            "engagement_count": len({findings[m][3] for m in members}), "hidden_engagements": hidden,
            "still_open": last["open"], "regressed": any(x["relation"] == "REFOUND" for x in entries),
            "entries": entries,
        })
    out.sort(key=lambda r: (not r["still_open"], -r["engagement_count"], _SEV_RANK.get(r["severity"], 99),
                            (r["title"] or "").lower(), r["key"]))
    return out[:MAX_RECURRING], len(out)


async def repeat_findings(db: AsyncSession, current_user, engagements: list, statuses) -> dict:
    """Repeat findings from the finding links (as opposed to ``recurring``,
    which guesses from templates and titles): counts by relation and of
    the verifications recorded, per engagement, and the chains. Counts
    cover every engagement of the client; chains name only findings of
    engagements where the caller holds finding_view and engagement_view."""
    from auth.rbac import scope_filter
    from models.finding_history import FindingLink, FindingVerification

    eng_ids = [e.id for e in engagements]
    by_id = {e.id: e for e in engagements}
    counts = {"still_open": 0, "refound": 0, "partially_fixed": 0, "related": 0, "fixed": 0, "not_tested": 0}
    key = {"STILL_OPEN": "still_open", "REFOUND": "refound", "PARTIALLY_FIXED": "partially_fixed",
           "RELATED": "related", "FIXED": "fixed", "NOT_TESTED": "not_tested"}
    per: dict = {e.id: {"repeat": 0, "fixed": 0, "not_tested": 0} for e in engagements}
    if not eng_ids:
        return {"counts": {**counts, "repeat": 0}, "per_engagement": [], "chains": [], "chains_total": 0}

    links = (await db.execute(
        select(FindingLink.finding_id, FindingLink.previous_finding_id, FindingLink.relation, Finding.engagement_id)
        .join(Finding, Finding.id == FindingLink.finding_id)
        .where(Finding.engagement_id.in_(eng_ids)).limit(20000))).all()
    for _fid, _prev, rel, eid in links:
        rel = getattr(rel, "value", rel)
        counts[key[rel]] += 1
        if rel in _CHAIN_RELATIONS:
            per[eid]["repeat"] += 1
    for outcome, eid, n in (await db.execute(
            select(FindingVerification.outcome, FindingVerification.engagement_id, func.count())
            .where(FindingVerification.engagement_id.in_(eng_ids))
            .group_by(FindingVerification.outcome, FindingVerification.engagement_id))).all():
        k = key[getattr(outcome, "value", outcome)]
        counts[k] += n
        per[eid][k] += n

    ids = {f for f, *_ in links} | {p for _f, p, *_ in links if p}
    findings = {}
    if ids:
        for fid, title, sev, st, eid, num in (await db.execute(
                select(Finding.id, Finding.title, Finding.severity, Finding.status, Finding.engagement_id,
                       Finding.report_number)
                .where(Finding.id.in_(list(ids)), Finding.engagement_id.in_(eng_ids)))).all():
            findings[fid] = (title, sev, st, eid, num)
    q = select(Engagement.id).where(Engagement.id.in_(eng_ids))
    for perm in (Permission.FINDING_VIEW, Permission.ENGAGEMENT_VIEW):
        clause = scope_filter(current_user, Engagement.id, perm)
        if clause is not None:
            q = q.where(clause)
    visible = set((await db.execute(q)).scalars().all())
    chains, total = repeat_chains([(f, p, getattr(r, "value", r)) for f, p, r, _e in links if p],
                                  findings, by_id, visible, statuses)
    return {
        "counts": {**counts, "repeat": counts["still_open"] + counts["refound"] + counts["partially_fixed"]},
        "per_engagement": [{"engagement_id": e.id, "name": e.name, "start_date": e.start_date, **per[e.id]}
                           for e in engagements if any(per[e.id].values())],
        "chains": chains, "chains_total": total,
    }


async def client_analytics(db: AsyncSession, current_user, client_ids: set[str], *,
                           start: date, end: date) -> dict:
    """Everything GET /clients/{id}/analytics returns but the echo fields."""
    from auth.rbac import scope_filter

    statuses = await status_roles.finding_statuses(db)
    results = await status_roles.detection_results(db)

    engagements = (await db.execute(
        select(Engagement).where(Engagement.client_id.in_(client_ids))
        .order_by(Engagement.start_date.asc().nullslast(), Engagement.created_at.asc(), Engagement.id)
    )).scalars().all() if client_ids else []
    eng_ids = [e.id for e in engagements]

    finding_rows = (await db.execute(
        select(Finding.engagement_id, Finding.severity, Finding.status, Finding.created_at, Finding.closed_at)
        .where(Finding.engagement_id.in_(eng_ids))
    )).all() if eng_ids else []

    tc_rows = (await db.execute(
        select(TestCase.engagement_id, TestCase.detection_result, func.count(TestCase.id),
               func.count(case((TestCase.is_executed.is_(True), TestCase.id))))
        .where(TestCase.engagement_id.in_(eng_ids))
        .group_by(TestCase.engagement_id, TestCase.detection_result)
    )).all() if eng_ids else []

    # Recurring findings: record-level detail, so only engagements whose
    # findings (and the engagement itself) the caller may view.
    recurring_rows = []
    if eng_ids:
        q = (select(Finding.title, Finding.severity, Finding.status, Finding.engagement_id,
                    Finding.source_template_id)
             .where(Finding.engagement_id.in_(eng_ids)))
        for perm in (Permission.FINDING_VIEW, Permission.ENGAGEMENT_VIEW):
            clause = scope_filter(current_user, Finding.engagement_id, perm)
            if clause is not None:
                q = q.where(clause)
        recurring_rows = (await db.execute(q.order_by(Finding.created_at, Finding.id))).all()
    groups, total = recurring(recurring_rows, statuses, {e.id: e for e in engagements})

    return {
        "remediation": remediation([tuple(r) for r in finding_rows], statuses, engagements),
        "monthly": monthly_series([(r[1], r[2], r[3], r[4]) for r in finding_rows], start, end, statuses),
        "detection": detection([tuple(r) for r in tc_rows], results, engagements),
        "recurring": groups,
        "recurring_total": total,
        "repeat": await repeat_findings(db, current_user, list(engagements), statuses),
    }
