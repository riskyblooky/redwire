"""Fetch enabled intel feeds and store new items.

One implementation for the manual "Refresh feeds" endpoint and the
background refresher (they used to be two copies of the same loop).

Items dedupe on (feed_id, source_url) through the ``uq_intel_items_feed_source_url``
index with ``ON CONFLICT DO NOTHING``, so two refreshes running at once (two
workers, or a manual refresh during the background one) can't insert the
same item twice. Each feed is stored in its own savepoint: a bad row from
one feed can't abort the others.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta

import defusedxml.ElementTree as ET
import httpx
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from models.intel_feed import IntelFeed
from models.intel_item import IntelItem
from utils.ssrf import OutboundURLError, validate_outbound_url
from utils.timeutil import parse_iso_utc, to_naive_utc

logger = logging.getLogger(__name__)

_ATOM = "{http://www.w3.org/2005/Atom}"
_CVE_RE = re.compile(r"CVE-\d{4}-\d+")
MAX_ENTRIES_PER_FEED = 30
ERROR_MAX = 1000  # stored error text, clipped


def _get_text(element, tag):
    el = element.find(tag)
    if el is not None and el.text:
        return el.text.strip()
    return None


def _strip_html(text):
    return re.sub(r"<[^>]+>", "", text)


def _parse_date(date_str):
    if not date_str:
        return None
    try:
        return parse_iso_utc(date_str)
    except (ValueError, TypeError):
        return None


def _parse_rss_date(date_str):
    if not date_str:
        return None
    from email.utils import parsedate_to_datetime
    try:
        return to_naive_utc(parsedate_to_datetime(date_str))
    except (ValueError, TypeError):
        return _parse_date(date_str)


def _synthetic_key(*parts) -> str:
    import hashlib
    digest = hashlib.sha256("\x1f".join(str(p or "") for p in parts).encode()).hexdigest()[:32]
    return f"urn:redwire:intel:{digest}"


def parse_entries(feed_type: str, resp: httpx.Response) -> list[dict]:
    """Turn a feed response into item dicts. Raises on unparseable XML/JSON."""
    entries = []
    if feed_type == "JSON":
        data = resp.json()
        # A top-level list (not the CISA KEV {"vulnerabilities": [...]} shape)
        # used to fail every refresh: .get on a list.
        vulns = data if isinstance(data, list) else (data.get("vulnerabilities") or [] if isinstance(data, dict) else [])
        for v in vulns[:MAX_ENTRIES_PER_FEED]:
            if not isinstance(v, dict):
                continue
            cve = v.get("cveID")
            entries.append({
                "title": v.get("vulnerabilityName") or cve or "Unknown",
                "content": v.get("shortDescription", ""),
                # No CVE id: no shared ".../detail/" URL that would collapse
                # every such entry into one item; keyed by content instead.
                "source_url": f"https://nvd.nist.gov/vuln/detail/{cve}" if cve else _synthetic_key(v.get("vulnerabilityName"), v.get("dateAdded")),
                "cve_id": v.get("cveID"),
                "item_type": "CVE",
                "severity": "HIGH" if v.get("knownRansomwareCampaignUse") == "Known" else None,
                "published_at": _parse_date(v.get("dateAdded")),
            })
        return entries

    root = ET.fromstring(resp.text)
    items_el = root.findall(".//item") or root.findall(f".//{_ATOM}entry")
    for el in items_el[:MAX_ENTRIES_PER_FEED]:
        title = _get_text(el, "title") or _get_text(el, f"{_ATOM}title") or "Untitled"
        link = _get_text(el, "link") or ""
        if not link:
            link_el = el.find(f"{_ATOM}link")
            if link_el is not None:
                link = link_el.get("href", "")
        desc = _get_text(el, "description") or _get_text(el, f"{_ATOM}summary") or ""
        pub_date = _get_text(el, "pubDate") or _get_text(el, f"{_ATOM}updated") or ""
        if not link:
            # No link: dedupe on the entry's guid / id, else a stable hash.
            # A linkless entry had no conflict key and was re-inserted on
            # every refresh.
            link = (_get_text(el, "guid") or _get_text(el, f"{_ATOM}id")
                    or _synthetic_key(title, pub_date))
        m = _CVE_RE.search(title)
        cve_id = m.group(0) if m else None
        item_type = "CVE" if cve_id else "ARTICLE"
        lowered = title.lower()
        if any(kw in lowered for kw in ("advisory", "alert", "bulletin")):
            item_type = "ADVISORY"
        elif any(kw in lowered for kw in ("exploit", "poc", "proof of concept")):
            item_type = "EXPLOIT"
        entries.append({
            "title": title,
            "content": _strip_html(desc)[:2000] if desc else None,
            "source_url": link,
            "cve_id": cve_id,
            "item_type": item_type,
            "published_at": _parse_rss_date(pub_date),
        })
    return entries


def _row(feed: IntelFeed, entry: dict) -> dict:
    """Column values for one entry, clipped to the column sizes so one
    over-long field can't fail the insert."""
    now = datetime.utcnow()
    clip = lambda v, n: v[:n] if isinstance(v, str) else v  # noqa: E731
    return {
        "id": str(uuid.uuid4()),
        "title": clip(entry.get("title") or "Untitled", 500),
        "content": entry.get("content"),
        "source": clip(feed.name, 255),
        "source_url": entry.get("source_url") or None,
        "item_type": clip(entry.get("item_type") or "OTHER", 20),
        "severity": clip(entry.get("severity"), 20),
        "cve_id": clip(entry.get("cve_id"), 50),
        "published_at": entry.get("published_at"),
        "feed_id": feed.id,
        "created_at": now,
        "updated_at": now,
    }


async def store_entries(db, feed: IntelFeed, entries: list[dict]) -> int:
    """Insert entries not already stored for this feed; returns how many were new."""
    new = 0
    for entry in entries:
        stmt = pg_insert(IntelItem).values(**_row(feed, entry))
        if entry.get("source_url"):
            stmt = stmt.on_conflict_do_nothing(
                index_elements=["feed_id", "source_url"],
                index_where=IntelItem.feed_id.isnot(None) & IntelItem.source_url.isnot(None),
            )
        result = await db.execute(stmt)
        new += result.rowcount or 0
    return new


async def _fetch(client: httpx.AsyncClient, feed: IntelFeed) -> httpx.Response:
    headers = {"User-Agent": "RedWire/1.0"}
    if getattr(feed, "verify_tls", True):
        return await client.get(feed.url, headers=headers)
    logger.warning("TLS verification DISABLED for intel feed %r (%s)", feed.name, feed.url)
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False, verify=False) as insecure:
        return await insecure.get(feed.url, headers=headers)


def _error_text(message: str) -> str:
    return message[:ERROR_MAX]


async def _record(db, feed_id: str, *, error: str | None) -> None:
    """Write the feed's health: a success sets last_fetched_at, a failure
    last_error / last_error_at. A plain UPDATE by id, so it works after a
    rolled-back savepoint has expired the feed object."""
    now = datetime.utcnow()
    values = {"last_fetched_at": now} if error is None else {"last_error": _error_text(error), "last_error_at": now}
    await db.execute(update(IntelFeed).where(IntelFeed.id == feed_id).values(**values))


async def refresh_enabled_feeds(db) -> tuple[int, int]:
    """Fetch every enabled feed and store new items, recording each feed's
    health (success time, or the error and its time). Disabled feeds are not
    fetched. Then applies the retention setting, if on. Commits.
    Returns (new items, feeds processed)."""
    feeds = (await db.execute(select(IntelFeed).where(IntelFeed.enabled == True))).scalars().all()  # noqa: E712
    total_new = 0
    seen: dict[str, set[str]] = {}  # feed id -> source_urls in this fetch (fetched OK)
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        for feed in feeds:
            name, feed_id = feed.name, feed.id
            error = None
            try:
                # SSRF guard (GHSA-f33c-g6w5-6xm6): validate at fetch time;
                # redirects are disabled on the clients.
                try:
                    await validate_outbound_url(feed.url)
                except OutboundURLError as exc:
                    logger.warning("Skipping intel feed %r: %s", feed.url, exc)
                    error = f"URL refused: {exc}"
                else:
                    resp = await _fetch(client, feed)
                    if resp.status_code != 200:
                        error = f"HTTP {resp.status_code}" + (f" {resp.reason_phrase}" if resp.reason_phrase else "")
                    else:
                        try:
                            entries = await asyncio.to_thread(parse_entries, feed.feed_type, resp)  # XML parse: off the loop
                        except (ET.ParseError, ValueError) as exc:
                            logger.warning("Intel feed %r returned an unparseable body", name)
                            error = f"Unparseable {feed.feed_type} body: {exc}"
                        else:
                            async with db.begin_nested():
                                total_new += await store_entries(db, feed, entries)
                            seen[feed_id] = {e["source_url"] for e in entries if e.get("source_url")}
            except Exception as exc:  # one feed's failure must not stop the rest
                logger.warning("Error refreshing intel feed %r: %s", name, exc)
                error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            try:
                async with db.begin_nested():
                    await _record(db, feed_id, error=error)
            except Exception as exc:
                logger.warning("Could not record health of intel feed %r: %s", name, exc)
    await db.commit()
    try:
        purged = await purge_expired_items(db, seen)
        if purged:
            logger.info("[Intel] Retention removed %d reviewed/dismissed feed items", purged)
    except Exception as exc:
        logger.warning("Intel retention purge failed: %s", exc)
        await db.rollback()
    return total_new, len(feeds)


# ── Retention ───────────────────────────────────────────────────

RETENTION_KEY = "intel_retention_days"


async def retention_days(db) -> int:
    from models.auth_settings import AuthSetting
    row = await db.get(AuthSetting, RETENTION_KEY)
    try:
        return max(0, int(str(row.value).strip())) if row and row.value is not None else 0
    except ValueError:
        return 0


async def purge_expired_items(db, fetched: dict[str, set[str]]) -> int:
    """Delete feed items past the retention window (off by default): only
    REVIEWED / DISMISSED items, linked to nothing, with no attachments, from
    a feed fetched successfully this cycle and no longer in its current
    entries (an item still in the feed would come straight back as NEW).
    Commits. Returns how many were deleted."""
    days = await retention_days(db)
    if not days or not fetched:
        return 0
    from models.associations import IntelItemFinding, IntelItemNote, IntelItemTestCase
    from models.intel_attachment import IntelAttachment
    from models.intel_item import IntelReviewStatus
    cutoff = datetime.utcnow() - timedelta(days=days)
    removed = 0
    for feed_id, current in fetched.items():
        conds = [
            IntelItem.feed_id == feed_id,
            IntelItem.review_status.in_([IntelReviewStatus.REVIEWED, IntelReviewStatus.DISMISSED]),
            func.coalesce(IntelItem.reviewed_at, IntelItem.created_at) < cutoff,
            ~exists().where(IntelItemFinding.intel_item_id == IntelItem.id),
            ~exists().where(IntelItemTestCase.intel_item_id == IntelItem.id),
            ~exists().where(IntelItemNote.intel_item_id == IntelItem.id),
            ~exists().where(IntelAttachment.intel_item_id == IntelItem.id),
        ]
        if current:
            conds.append(IntelItem.source_url.notin_(current))
        result = await db.execute(delete(IntelItem).where(*conds).execution_options(synchronize_session=False))
        removed += result.rowcount or 0
    await db.commit()
    return removed
