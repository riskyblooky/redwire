"""Variables in finding / test case / runbook template text.

A template's text can hold ``{{ engagement.name }}``, ``{{ client.name }}``,
``{{ asset.name }}`` and the like. They are filled in when the template is
applied: a finding or test case made with **Use Template…** (the page calls
``POST /engagements/{engagement_id}/template-variables/resolve`` and puts the
result in the form) and a runbook apply (``routers/runbooks.py``, server side).
This module is the one implementation of the rules; both go through
``resolve_fields``.

The names and their values match the Word report templates' variables
(``utils/reports/word/variables.py``) where those exist, so ``{{
engagement.name }}`` means the same in both places.

**Not a template engine.** Nothing here evaluates the text: a token is
replaced only when its name is in ``VARIABLES`` (a fixed whitelist), by a
plain string. ``{{ 7*7 }}``, ``{{ config }}`` or ``{{ ''.__class__ }}``
match no variable and stay exactly as written. The replacement is one
``re.sub`` pass, so a value that itself contains ``{{ … }}`` is never
re-expanded.

**Escaping.** Values are data, not markup. Plain fields (a title) take the
value as text with control characters and line breaks flattened; the
markdown fields (description, impact, steps, …) also get the characters
markdown or HTML would interpret escaped, so a client named
``<img onerror=…>`` or ``**ACME**`` shows as typed.

**Unknown and unavailable.** A ``{{ … }}`` that isn't a variable is left as
it is and listed in ``unknown``; a variable with no value in this context
(``asset.name`` with no asset, engagement fields the user can't view) is left
as it is and listed in ``unavailable``. Nothing is silently blanked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# (name, group, description, example). The order is the order of the
# editors' "Insert variable" menu. Names marked in the description as the
# Word variable carry the same value as in a Word report template.
VARIABLES: list[tuple[str, str, str, str]] = [
    ("engagement.name", "Engagement", "Engagement name (as in Word templates).", "Operation Nightfall"),
    ("engagement.client", "Engagement", "Client name as recorded on the engagement (as in Word templates).", "ACME Corp"),
    ("engagement.type", "Engagement", "Engagement type (as in Word templates).", "Red Team"),
    ("engagement.status", "Engagement", "Engagement status (as in Word templates).", "In Progress"),
    ("engagement.start_date", "Engagement", "Start date, long form (as in Word templates).", "3 November 2026"),
    ("engagement.end_date", "Engagement", "End date, long form (as in Word templates).", "28 November 2026"),
    ("client.name", "Client", "Linked client's name; the engagement's client name when none is linked (as in Word templates).", "ACME Corp"),
    ("client.contact_name", "Client", "Linked client's contact (as in Word templates).", "Jane Doe"),
    ("asset.name", "Asset", "The finding's asset names, comma-separated. Only when the finding has assets.", "VPN portal"),
    ("asset.identifier", "Asset", "The finding's asset identifiers (IP, host, URL), comma-separated.", "vpn.acme.example"),
    ("operator.name", "Operator", "You: your full name, else your username.", "Alex Smith"),
    ("operator.username", "Operator", "You: your username.", "asmith"),
    ("today", "Date", "Today's date, long form (like report.date in Word templates).", "15 December 2026"),
    ("today_iso", "Date", "Today's date, ISO 8601 (like report.date_iso).", "2026-12-15"),
]
NAMES = frozenset(v[0] for v in VARIABLES)

# Every ``{{ … }}`` on one line, up to a sane length: the candidates. The
# inside is then checked against the name grammar and the whitelist.
_TOKEN = re.compile(r"\{\{([^{}\n]{0,200})\}\}")
# A variable name: one word, or up to four dotted words (``engagement.name``,
# ``counts.testcases.total``). The markdown editor may store an underscore as
# ``\_``; the backslash is ignored when matching.
_NAME = re.compile(r"[a-z_]+(?:\.[a-z_]+){0,3}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
# Markdown / HTML characters escaped in a value put into a markdown field.
# ``& < >`` become entities (both the editor's parser and the report's turn
# them back into the character, as text); the rest take a backslash, which
# CommonMark and Python-Markdown both honour.
_MD_BACKSLASH = re.compile(r"([\\`*_\[\]#])")
# A block marker: "- x", "+ x", "1. x", "1) x", or a setext "===" / "---".
_MD_LINE_START = re.compile(r"^(?:[-+](?=\s|$)|\d{1,9}(?=[.)](?:\s|$))|[=-]+$)")

# Values are single-line and bounded: a joined asset list can't balloon a
# field.
MAX_VALUE = 1000

# The plain-text fields (everything else is markdown).
PLAIN_FIELDS = frozenset({"title"})


def _plain(value: str) -> str:
    return _CONTROL.sub(" ", value).strip()[:MAX_VALUE]


def escape_markdown(value: str, *, line_start: bool = True) -> str:
    """A value as literal text inside markdown: no markup, no HTML.
    ``line_start``: the value begins a line, so a leading list marker is
    escaped too."""
    v = _plain(value)
    v = v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    v = _MD_BACKSLASH.sub(r"\\\1", v)
    return _escape_line_start(v) if line_start else v


def _escape_line_start(v: str) -> str:
    """Backslash a list marker / setext underline at the start of a value
    (``- x`` → ``\\- x``) or the delimiter after a leading number
    (``1. x`` → ``1\\. x``), so a value never starts a list."""
    m = _MD_LINE_START.match(v)
    if not m:
        return v
    if v[0].isdigit():
        # "1. foo" / "1) foo": escape the delimiter that follows the number.
        return v[:m.end()] + "\\" + v[m.end():]
    return "\\" + v


@dataclass
class Resolution:
    text: Optional[str]
    unknown: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)


# The markdown editor autolinks a typed name that looks like a domain
# (``operator.name``: ``.name`` is a TLD), storing ``[operator.name](http://operator.name)``.
_AUTOLINK = re.compile(r"\[([^\[\]()]{1,100})\]\((?:https?://)?([^()\s]{1,120}?)/?\)")


def _norm(inner: str) -> str:
    """The variable name inside a token, undoing what the editor stores:
    ``\\_`` for ``_`` and an autolink around a dotted name."""
    name = inner.strip().replace("\\_", "_")
    m = _AUTOLINK.fullmatch(name)
    if m and m.group(1) == m.group(2):
        name = m.group(1)
    return name


def resolve_text(text: Optional[str], values: dict[str, Optional[str]], *, rich: bool,
                 max_len: Optional[int] = None, names: Optional[frozenset] = None,
                 blank_unresolved: bool = False) -> Resolution:
    """Replace the whitelisted tokens in ``text``.

    ``values`` maps a variable name to its value, or None when it has none
    here. ``rich`` escapes values for a markdown field. ``names``: the
    whitelist (default: the template variables, ``NAMES``; report text
    passes the report-scoped list, ``utils/reports/variables.py``).
    ``blank_unresolved``: a token shaped like a variable name that is
    unknown or has no value becomes '' instead of staying as typed (a
    document that goes to a client); anything else in braces (``{{7*7}}``
    in a write-up) is always kept. Either way it is listed."""
    names = NAMES if names is None else names
    if not text:
        return Resolution(text)
    unknown: list[str] = []
    unavailable: list[str] = []

    def sub(m: re.Match) -> str:
        name = _norm(m.group(1))
        if not _NAME.fullmatch(name) or name not in names:
            unknown.append(name)
            return '' if blank_unresolved and _NAME.fullmatch(name) else m.group(0)
        value = values.get(name)
        if value is None:
            unavailable.append(name)
            return '' if blank_unresolved else m.group(0)
        if not rich:
            return _plain(value)
        before = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
        return escape_markdown(value, line_start=not before.strip())

    out = _TOKEN.sub(sub, text)
    if max_len is not None and len(out) > max_len:
        out = out[:max_len]
    return Resolution(out, list(dict.fromkeys(unknown)), list(dict.fromkeys(unavailable)))


def resolve_fields(fields: dict[str, Optional[str]], values: dict[str, Optional[str]],
                   max_lens: Optional[dict[str, int]] = None) -> tuple[dict[str, Optional[str]], list[str], list[str]]:
    """Resolve several template fields at once: (resolved, unknown, unavailable).
    ``title`` is plain text; every other field is markdown."""
    out: dict[str, Optional[str]] = {}
    unknown: list[str] = []
    unavailable: list[str] = []
    for key, text in fields.items():
        r = resolve_text(text, values, rich=key not in PLAIN_FIELDS, max_len=(max_lens or {}).get(key))
        out[key] = r.text
        unknown += r.unknown
        unavailable += r.unavailable
    return out, list(dict.fromkeys(unknown)), list(dict.fromkeys(unavailable))


def _long_date(d) -> str:
    # Same form as the Word context's dates ("3 November 2026").
    from utils.reports.word.context import _long_date as word_long_date
    return word_long_date(d)


def _title(v) -> str:
    from utils.reports.word.context import _title as word_title
    return word_title(v)


async def build_values(db: AsyncSession, user, engagement_id: str, *,
                       asset_ids: Iterable[str] = ()) -> dict[str, Optional[str]]:
    """The variable values for applying a template in this engagement, as
    ``user``. Only what the user can already see there: the engagement and
    client fields need engagement_view on it, the asset fields asset_view
    (and only assets of this engagement). Missing ones are None."""
    from auth.rbac import has_engagement_perm
    from models.asset import Asset
    from models.client import Client
    from models.engagement import Engagement
    from models.permission import Permission

    now = datetime.now(timezone.utc).date()
    values: dict[str, Optional[str]] = {name: None for name in NAMES}
    values.update({
        "operator.name": (user.full_name or "").strip() or user.username,
        "operator.username": user.username,
        "today": _long_date(now),
        "today_iso": now.isoformat(),
    })

    eng = await db.get(Engagement, engagement_id)
    if eng is None:
        return values
    if await has_engagement_perm(user, engagement_id, Permission.ENGAGEMENT_VIEW, db):
        client = await db.get(Client, eng.client_id) if eng.client_id else None
        values.update({
            "engagement.name": eng.name or "",
            "engagement.client": eng.client_name or "",
            "engagement.type": _title(eng.engagement_type),
            "engagement.status": _title(eng.status),
            # An unset date has no value: the token stays and is reported.
            "engagement.start_date": _long_date(eng.start_date) or None,
            "engagement.end_date": _long_date(eng.end_date) or None,
            "client.name": (client.name if client else None) or eng.client_name or "",
            "client.contact_name": (client.contact_name if client else None) or None,
        })

    ids = list(dict.fromkeys(a for a in asset_ids if a))
    if ids and await has_engagement_perm(user, engagement_id, Permission.ASSET_VIEW, db):
        rows = (await db.execute(
            select(Asset).where(Asset.id.in_(ids), Asset.engagement_id == engagement_id)
        )).scalars().all()
        by_id = {a.id: a for a in rows}
        assets = [by_id[i] for i in ids if i in by_id]
        if assets:
            values["asset.name"] = ", ".join(a.name for a in assets if a.name)
            values["asset.identifier"] = ", ".join(a.identifier for a in assets if a.identifier)
    return values


def catalogue() -> list[dict]:
    return [{"name": n, "group": g, "description": d, "example": e} for n, g, d, e in VARIABLES]
