from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, DBAPIError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from rate_limit import limiter
import logging
import os
import config
import re
import asyncio
from contextlib import asynccontextmanager

from logging_setup import configure_logging

configure_logging()

# Import database
from database import Base, engine
import utils.storage_tx  # noqa: F401  registers the session events that keep storage in step

# Import routers
from routers import auth, engagements, engagements_transfer, findings, users, assets, testcases, calendar, analytics, reports, report_jobs, admin, websocket, stats, templates, discussions, evidence, vault, testcase_templates, permissions, notes, tags, runbooks, report_layouts, report_layout_templates, report_blocks, report_content, report_variables, report_docx_templates, engagement_reports, report_themes, marking_profiles, clients, cleanup_artifacts, auth_settings, email_templates, api_tokens, configurable_types, search, attack_graph, chain_links, wordlist, notifications, automations, ai, intel, infra, skills, dashboard_widgets, stats_pages, custom_fields, changelog, upload_limits, scoring, finding_statuses, finding_history, detection_results, template_workflow, page_reminders, template_coverage, template_transfer, infra_domains, plugins as plugins_router
from routers import imports as imports_router
from routers import template_history as template_history_router
from routers import template_variables as template_variables_router
from routers import spray as spray_router
from routers import help as help_router
from routers import security_center as security_center_router
from routers import system_status as system_status_router
from routers import usage as usage_router
from routers import attack_techniques as attack_techniques_router
from routers import markdown_images as markdown_images_router
from routers import remediation as remediation_router
from routers import user_preferences as user_preferences_router
from routers import setup_checklist as setup_checklist_router
from routers import saved_views as saved_views_router
from plugin_loader import plugin_registry
from utils.event_bus import event_bus
from schemas.system import Health, RootInfo

logger = logging.getLogger(__name__)

# OpenAPI tag descriptions for /docs
openapi_tags = [
    # ── Meta ──────────────────────────────────────────────────────────
    {"name": "root", "description": "Service root — returns basic identity information for the running instance"},
    {"name": "health", "description": "Liveness probe reporting version, git commit, and build time from the deployed image"},

    # ── Core ──────────────────────────────────────────────────────────
    {"name": "authentication", "description": "Login, registration, token refresh, logout, 2FA (TOTP), and SAML SSO"},
    {"name": "users", "description": "User profile and account management"},
    {"name": "admin", "description": "User administration, role management, registration codes"},
    {"name": "security-center", "description": "Admin Security Center: sign-in events, web traffic, accounts, posture, audit"},
    {"name": "system-status", "description": "Admin → About system status: version, migrations, database, object store, disk, Redis, TLS, backups"},
    {"name": "usage", "description": "Anonymous feature-usage analytics: browser counts in, Admin → Usage out"},
    {"name": "permissions", "description": "Groups, roles, and RBAC management"},
    {"name": "api-tokens", "description": "Long-lived API tokens for scripting and automation. Supports read-only (ro) and read-write (rw) permissions"},
    {"name": "admin-auth-settings", "description": "LDAP and SAML SSO configuration (admin only)"},
    {"name": "email-templates", "description": "Text and branding of outgoing emails (admin only)"},

    # ── Engagements & Resources ──────────────────────────────────────
    {"name": "engagements", "description": "Penetration test engagements and operations"},
    {"name": "findings", "description": "Vulnerability findings within engagements"},
    {"name": "assets", "description": "Target assets and hosts"},
    {"name": "testcases", "description": "Test case management and execution tracking"},
    {"name": "notes", "description": "Engagement notes with real-time collaboration and linking"},
    {"name": "vault", "description": "Secure credential and secret storage within engagements"},
    {"name": "cleanup-artifacts", "description": "Post-engagement cleanup item tracking and remediation"},
    {"name": "remediation", "description": "Cross-engagement remediation queue: progress, open criticals / highs and pending cleanup per engagement"},
    {"name": "evidence", "description": "Evidence file uploads and management for findings"},
    {"name": "markdown-images", "description": "Inline image uploads for markdown-embedded images in notes, findings, and test cases"},
    {"name": "discussions", "description": "Threaded discussions on findings and test cases"},
    {"name": "tags", "description": "Finding tags and categorization labels"},

    # ── Reporting ────────────────────────────────────────────────────
    {"name": "reports", "description": "Report generation and export (PDF, Word, HTML, Markdown, spreadsheet, JSON archive), and render jobs: reports built in the background, several files from one request"},
    {"name": "report-layouts", "description": "Per-engagement report section layouts and ordering"},
    {"name": "report-layout-templates", "description": "Reusable report layout templates"},
    {"name": "report-blocks", "description": "Report block kinds: what a layout section can be, with each kind's options schema"},
    {"name": "report-content", "description": "The report content library: text maintained once (methodology, disclaimers, severity definitions) that layout text blocks link to"},
    {"name": "report-variables", "description": "The variables report text can use ({{ engagement.name }}, {{ counts.critical }}), for the layout editor"},
    {"name": "report-docx-templates", "description": "Customer Word (.docx) report templates (docxtpl / Jinja), their variable reference and the starter template"},
    {"name": "engagement-reports", "description": "An engagement's saved and uploaded reports: the current (pinned) report, labels, marking an evidence file as a report"},
    {"name": "report-themes", "description": "Report visual themes and branding customization"},
    {"name": "marking-profiles", "description": "Classification / portion-marking policies (TLP, IC/DoD, custom)"},

    # ── Templates ────────────────────────────────────────────────────
    {"name": "finding-templates", "description": "Finding templates for reusable vulnerability definitions"},
    {"name": "testcase-templates", "description": "Test case template library for repeatable test procedures"},
    {"name": "runbooks", "description": "Runbook templates and execution step tracking"},

    # ── Organization ─────────────────────────────────────────────────
    {"name": "clients", "description": "Client organization management"},
    {"name": "configurable-types", "description": "Custom type management for assets, engagements, clients, findings, and more"},
    {"name": "template-workflow", "description": "Template status labels and colours, and whether each template library needs review"},
    {"name": "page-reminders", "description": "Admin-set reminder banners per engagement tab and list page"},
    {"name": "template-transfer", "description": "Export finding / test case templates and runbooks as portable JSON, and import them with a per-item preview"},
    {"name": "template-library", "description": "Across the template libraries: ATT&CK coverage of the test case and finding templates"},
    {"name": "template-variables", "description": "Variables in finding / test case / runbook template text ({{ engagement.name }} …): the list, and resolving them for an engagement"},
    {"name": "detection-results", "description": "Admin-configurable test case detection results: whether the blue team caught each test"},
    {"name": "finding-statuses", "description": "Admin-configurable finding statuses: labels, colours, order and the roles that bind workflow behaviour"},

    # ── Intelligence & Search ────────────────────────────────────────
    {"name": "search", "description": "Global cross-resource search across engagements, findings, assets, and more"},
    {"name": "attack-graph", "description": "Attack path graph visualization data and MITRE ATT&CK mapping"},
    {"name": "finding-history", "description": "Links from a finding to the same finding in the client's earlier engagements, suggestions, and the review of previous findings"},
    {"name": "chain-links", "description": "Directed \"led to\" links between an engagement's test cases, findings and vault items that draw its attack chain"},
    {"name": "scoring", "description": "Available finding scoring models, and server-side evaluation of one"},
    {"name": "attack", "description": "MITRE ATT&CK technique catalog lookup and enumeration"},
    {"name": "wordlist", "description": "Password and wordlist management for credential testing"},
    {"name": "spray", "description": "Password-spraying job orchestration and results tracking"},
    {"name": "intelligence", "description": "Threat intelligence feeds, CVEs, advisories, and intel-to-engagement linking"},
    {"name": "infrastructure", "description": "Red team infrastructure and asset tracking for C2, VPS, redirectors, and point of presence; domains, expiry alerts and engagement usage history"},
    {"name": "skills", "description": "Skill categories, individual skills, user proficiency, and engagement skill requirements"},
    {"name": "imports", "description": "Scanner and tool output import (Nessus, Burp Suite, Nuclei, Nmap) with preview and commit workflow"},

    # ── Analytics & Stats ────────────────────────────────────────────
    {"name": "analytics", "description": "Dashboard analytics, trends, and usage statistics"},
    {"name": "stats", "description": "Engagement-level and global statistics summaries"},
    {"name": "calendar", "description": "Engagement calendar and scheduling views"},
    {"name": "dashboard", "description": "Dashboard widget definitions and user layout customization"},
    {"name": "stats-pages", "description": "Global, shared, tabbed stats pages (admin/curator-managed)"},
    {"name": "saved-views", "description": "Personal saved views: named filter sets for the global findings, test case and asset lists"},
    {"name": "custom-field-definitions", "description": "Admin-defined custom fields on assets, testcases, findings, and clients"},

    # ── Automation & Notifications ───────────────────────────────────
    {"name": "automations", "description": "Automation rules and event-driven actions. Two scopes: org-wide rules (admin-curated) and per-user personal rules (owner-scoped, notify-self only)"},
    {"name": "notifications", "description": "User notifications, preferences, and unread counts"},

    # ── AI ────────────────────────────────────────────────────────────
    {"name": "ai", "description": "AI assistant configuration, LLM chat proxy, and model management"},

    # ── Real-time ────────────────────────────────────────────────────
    {"name": "websocket", "description": "Real-time WebSocket connections for collaboration and live updates"},

    # ── Plugins ──────────────────────────────────────────────────────
    {"name": "plugins", "description": "Plugin management, settings, and extension point discovery"},

    # ── In-app docs ───────────────────────────────────────────────────
    {"name": "changelog", "description": "In-app release notes and the per-user \"seen up to\" marker"},
    {"name": "upload-limits", "description": "Upload size caps the server enforces, for client-side checks"},
    {"name": "help", "description": "In-app Markdown help guides"},
]


# ── Background Intel Feed Refresh ────────────────────────────────

async def _refresh_intel_feeds_background():
    """Periodically refresh intel feeds in the background."""
    from database import AsyncSessionLocal
    from utils.intel_refresh import refresh_enabled_feeds

    interval = int(os.getenv("INTEL_REFRESH_INTERVAL", "7200"))  # Default: 2 hours
    logger.info(f"[Intel] Background feed refresh enabled (every {interval}s)")

    # Wait 30s on startup before first refresh
    await asyncio.sleep(30)

    from utils.cluster import claim

    while True:
        # With several workers, only one refreshes per interval: the claim
        # expires a minute before the next cycle so a dead worker's slot
        # passes to another one.
        if not await claim("intel-refresh", max(60, interval - 60)):
            await asyncio.sleep(interval)
            continue
        try:
            async with AsyncSessionLocal() as db:
                total_new, processed = await refresh_enabled_feeds(db)
                logger.info(f"[Intel] Auto-refresh complete: {total_new} new items from {processed} feeds")
            if total_new:
                from routers.intel import _notify_intel_change
                await _notify_intel_change()
        except Exception as e:
            logger.warning(f"[Intel] Background refresh error: {e}")

        await asyncio.sleep(interval)


# ── Daily domain expiry check ────────────────────────────────────

async def _domain_expiry_background():
    """Once a day (DOMAIN_EXPIRY_CHECK_INTERVAL seconds), notify infra_edit
    holders about domains and servers 30 / 14 / 3 days from expiry or
    expired, and mark lapsed ones EXPIRED (utils/infra_lifecycle.run_infra_expiry_check)."""
    from database import AsyncSessionLocal
    from utils.cluster import claim
    from utils.infra_lifecycle import run_infra_expiry_check

    interval = max(300, int(os.getenv("DOMAIN_EXPIRY_CHECK_INTERVAL", "86400")))  # Default: daily
    logger.info(f"[Infra] Domain expiry check enabled (every {interval}s)")
    await asyncio.sleep(60)
    while True:
        # One worker per interval; the per-domain notice marker also keeps a
        # second run from notifying twice.
        if await claim("domain-expiry", max(60, interval - 60)):
            try:
                async with AsyncSessionLocal() as db:
                    notices = await run_infra_expiry_check(db)
                if notices:
                    logger.info(f"[Infra] Expiry check: {len(notices)} notice(s) sent")
            except Exception as e:
                logger.warning(f"[Infra] Domain expiry check error: {e}")
        await asyncio.sleep(interval)


async def _seed_admin_user(session_factory):
    """Ensure an admin user exists with credentials from env vars.

    GHSA-28f5-4wcg-9pwv: this is a *bootstrap* function — its only job is
    to make sure a fresh database has at least one administrator. The
    previous shape looked the bootstrap user up by username and force-set
    ``role = ADMIN`` if they were anything else, which silently undid
    deliberate demotions (and, if the bootstrap row had been deleted,
    promoted whichever self-registered user happened to claim the
    configured ``ADMIN_USERNAME``). Switch the gate to "does any user
    with ``role == ADMIN`` exist?" — if yes, do nothing. The existing
    administrator population (be it the original bootstrap, a
    deliberately-promoted operator, or admin2 in dev) is the only thing
    the seeder cares about, and no row is ever rewritten.
    """
    from sqlalchemy import select
    from models.user import User, UserRole
    from auth.password import get_password_hash_async
    import uuid

    admin_email = os.getenv("ADMIN_EMAIL")
    admin_password = os.getenv("ADMIN_PASSWORD")
    admin_username = config.admin_username()

    if not admin_email or not admin_password:
        logger.warning("[Admin] ADMIN_EMAIL/ADMIN_PASSWORD not set, skipping admin seed")
        return

    async with session_factory() as db:
        # If any administrator already exists, leave the database alone.
        # The bootstrap user can be deliberately demoted, deleted, or
        # never have existed in the first place — that's an admin
        # decision and the seeder will not second-guess it.
        any_admin = await db.execute(
            select(User.id).where(User.role == UserRole.ADMIN).limit(1)
        )
        if any_admin.scalar_one_or_none():
            logger.info("[Admin] Existing administrator detected, skipping bootstrap seed")
            return

        # No admin at all — refuse to create the bootstrap row if the
        # configured username is already in use (it would be a
        # self-registered account that should never silently be
        # promoted; the operator must resolve the conflict deliberately).
        result = await db.execute(
            select(User).where(User.username == admin_username)
        )
        existing = result.scalar_one_or_none()
        if existing:
            logger.warning(
                f"[Admin] No administrator exists, but username "
                f"'{admin_username}' is taken by a non-admin user. Refusing "
                f"to auto-promote — resolve manually and restart."
            )
            return

        new_admin = User(
            id=str(uuid.uuid4()),
            username=admin_username,
            email=admin_email,
            hashed_password=await get_password_hash_async(admin_password),
            full_name="System Administrator",
            role=UserRole.ADMIN,
            is_active=True,
            must_change_password=True,
        )
        db.add(new_admin)
        await db.commit()
        logger.info(f"[Admin] Admin user '{admin_username}' created (no prior admin existed)")


@asynccontextmanager
async def lifespan(app):
    """Manage background tasks on startup/shutdown."""
    # ── Validate at-rest encryption keys (fail closed, GHSA-pg99-33rm-7wgq) ──
    # Refuse to start unless VAULT_ENCRYPTION_KEY and TOTP_ENCRYPTION_KEY are
    # set and valid Fernet keys. Never silently derive them from JWT_SECRET.
    from utils import vault_crypto
    from auth import crypto as totp_crypto
    vault_crypto.validate_key()
    totp_crypto.validate_key()
    # Same for the JWT signing key — the default is published in the repo.
    from auth import jwt as auth_jwt
    auth_jwt.validate_secret()

    # Load Bloom filter in background (it loads millions of rows, don't block startup)
    from utils.hash_utils import bloom_service
    from database import AsyncSessionLocal

    async def _load_bloom():
        try:
            await bloom_service.load_from_db(AsyncSessionLocal)
            logger.info("[Bloom] Bloom filter loaded successfully")
        except Exception as e:
            logger.warning(f"[Bloom] ERROR loading bloom filter: {e}")

    # ── Plugin Discovery ──
    logger.info("Discovering plugins...")
    plugin_registry.discover("plugins")
    # Overlay persisted enable/disable state so an admin's toggle survives a
    # restart/rebuild (the manifest default would otherwise re-enable it).
    await plugin_registry.apply_persisted_states(AsyncSessionLocal)
    # Wire the event-bus enabled-gate before plugins register their
    # subscribers so the predicate is in place from the very first
    # emit(). Closes over the live registry so a runtime toggle
    # takes effect immediately. GHSA-4jrh-3m3r-p448 follow-up.
    def _plugin_enabled(pid: str) -> bool:
        p = plugin_registry.plugins.get(pid)
        return bool(p and p.manifest.enabled and not p.error)
    event_bus.set_plugin_enabled_check(_plugin_enabled)
    plugin_registry.load_all(app=app, event_bus=event_bus, db_factory=AsyncSessionLocal)
    plugin_registry.mount_routes(app)
    logger.info(f"{len(plugin_registry.plugins)} plugin(s) loaded")

    # ── One-time startup work, one worker at a time (see utils/cluster) ──
    from utils.cluster import acquire_startup_lock, release_startup_lock
    _startup_lock = await acquire_startup_lock()

    # ── Seed admin user from env vars ──
    await _seed_admin_user(AsyncSessionLocal)

    # ── Seed default groups and roles ──
    from seed_permissions import seed_default_groups_and_roles
    await seed_default_groups_and_roles()

    # ── Seed everything else (tags, types, skills, templates, etc.) ──
    try:
        from seed_defaults import seed_all_defaults
        await seed_all_defaults()
    except Exception as e:
        # Never block startup on a seed failure — log and continue.
        logger.warning(f"[seed] WARN: seed_all_defaults failed: {e}")

    # ── One-shot at-rest encryption backfills (utils/startup_backfills) ──
    from utils.startup_backfills import run_encryption_backfills, start_background_backfills
    await run_encryption_backfills(AsyncSessionLocal)

    await release_startup_lock(_startup_lock)

    bloom_task = asyncio.create_task(_load_bloom())
    start_background_backfills()
    intel_task = asyncio.create_task(_refresh_intel_feeds_background())
    domain_expiry_task = asyncio.create_task(_domain_expiry_background())
    # Time-based automation triggers (engagement ending, phase overdue,
    # cleanup pending at reporting): one worker per pass via a cluster claim.
    from utils.automation_schedule import schedule_loop as _automation_schedule_loop
    automation_schedule_task = asyncio.create_task(_automation_schedule_loop(AsyncSessionLocal))
    # Cross-worker WebSocket fan-out (Redis pub/sub). Degrades to
    # single-process delivery if Redis is unreachable.
    from utils.ws_bus import bus as ws_bus
    import utils.collaboration  # noqa: F401  registers the bus handlers
    import utils.yjs_server  # noqa: F401
    await ws_bus.start()

    # Plugin enable/disable is in-memory per worker: apply other workers'
    # toggles from the bus at once, and resync from plugin_states every 30s
    # in case a bus message was missed.
    async def _on_plugin_toggle(p: dict) -> None:
        plugin = plugin_registry.plugins.get(p.get("id") or "")
        if plugin is not None and isinstance(p.get("enabled"), bool):
            plugin.manifest.enabled = p["enabled"]
    ws_bus.register("plugin_toggle", _on_plugin_toggle)

    async def _plugin_state_resync() -> None:
        while True:
            await asyncio.sleep(30)
            await plugin_registry.apply_persisted_states(AsyncSessionLocal, quiet=True)
    plugin_sync_task = asyncio.create_task(_plugin_state_resync())

    # Security Center: ingest nginx's JSON access log + prune by retention.
    from utils import http_log_ingest
    security_log_task = asyncio.create_task(http_log_ingest.run_forever())

    # Prune old activity pings / read notifications (/ audit log, opt-in).
    from utils.retention import retention_loop
    retention_task = asyncio.create_task(retention_loop(AsyncSessionLocal))

    # Anonymous usage analytics: flush counts each minute, people roll-up.
    from utils import usage_analytics
    usage_task = asyncio.create_task(usage_analytics.run_forever(AsyncSessionLocal))

    # Render jobs: delete expired files, fail jobs whose worker died.
    from utils.reports import jobs as report_jobs_mod
    report_jobs_task = asyncio.create_task(report_jobs_mod.sweep_loop())

    yield
    # Jobs this worker is building: marked failed now rather than when
    # their lease lapses.
    await report_jobs_mod.shutdown(timeout=5)
    # Let in-flight plugin event handlers (background tasks) finish briefly.
    from utils.event_bus import event_bus as _event_bus
    await _event_bus.drain(timeout=5)
    from utils.collaboration import drain_automations
    await drain_automations(timeout=10)
    await ws_bus.stop()
    bloom_task.cancel()
    intel_task.cancel()
    domain_expiry_task.cancel()
    automation_schedule_task.cancel()
    plugin_sync_task.cancel()
    security_log_task.cancel()
    retention_task.cancel()
    usage_task.cancel()
    report_jobs_task.cancel()
    for task in (bloom_task, intel_task, domain_expiry_task, automation_schedule_task, plugin_sync_task, security_log_task, retention_task, usage_task, report_jobs_task):
        try:
            await task
        except asyncio.CancelledError:
            pass


# Create FastAPI app
from version import VERSION as _PLATFORM_VERSION
app = FastAPI(
    title="RedWire - Red Team Reporting Platform",
    description="Secure platform for red team reporting and operations management",
    version=_PLATFORM_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_tags=openapi_tags,
    lifespan=lifespan,
)
app.state.limiter = limiter
async def _rate_limited(request: Request, exc: RateLimitExceeded):
    """slowapi's 429 response, plus a security event so throttled clients
    show up in the Security Center — at most one per client IP and path per
    minute, so a client hammering a throttled endpoint can't flood the log."""
    from utils.cluster import claim
    from utils.security_events import client_ip, record_security_event
    from utils.calendar_feed import redact_feed_token
    path = redact_feed_token(request.url.path)  # never log a feed URL's token
    if await claim(f"sec:429:{client_ip(request)}:{path}", 60):
        await record_security_event(
            "rate_limited", request=request, outcome="failure",
            reason=str(getattr(exc, "detail", "") or "rate limit exceeded"),
            details={"path": path, "method": request.method},
        )
    return _rate_limit_exceeded_handler(request, exc)


app.add_exception_handler(RateLimitExceeded, _rate_limited)


# Unique indexes that back "one of these" rules. The endpoints check first
# and answer 409 themselves; these catch the race the check can't (two
# requests at once), so it's a 409 rather than a 500.
_UNIQUE_CONFLICTS = {
    "uq_engagements_name_ci": "An engagement with this name already exists.",
    "uq_assets_engagement_identifier_ci": "This engagement already has an asset with that identifier.",
    "ix_users_email": "Another user already has this email address.",
    "ix_users_username": "Another user already has this username.",
    "uq_attacker_node_edges_pair": "Connection already exists",
    "uq_groups_one_default": "Another group was made the default at the same time; try again.",
    "uq_report_themes_one_default": "Another theme was made the default at the same time; try again.",
    "uq_report_docx_templates_default": "Another Word template was made the default at the same time; try again.",
    "uq_marking_profiles_one_default": "Another marking profile was made the default at the same time; try again.",
    "uq_report_layouts_one_default": "Another layout was made the default at the same time; try again.",
}


_NOT_NULL_RE = re.compile(r'null value in column "(\w+)"(?: of relation "(\w+)")? violates not-null constraint')
# Postgres foreign-key errors: a reference to a row that doesn't exist
# (a client-supplied id), or a delete of a row something still references.
_FK_MISSING_RE = re.compile(r'Key \((\w+)\)=\([^)]*\) is not present in table "(\w+)"')
_FK_IN_USE_RE = re.compile(r'update or delete on table "(\w+)" violates foreign key constraint')


async def _integrity_conflict(request: Request, exc: IntegrityError):
    text = str(getattr(exc, "orig", exc))
    for name, detail in _UNIQUE_CONFLICTS.items():
        if name in text:
            return JSONResponse(status_code=409, content={"detail": detail})
    # Any other unique violation is still a conflict, not a server error —
    # typically two requests racing past an "already exists?" check (e.g.
    # a double-clicked link button).
    if "duplicate key value violates unique constraint" in text:
        logging.getLogger(__name__).warning("Unique violation (%s %s): %s", getattr(request, "method", "?"),
                                            getattr(getattr(request, "url", None), "path", "?"),
                                            text.splitlines()[0][:300])
        return JSONResponse(status_code=409, content={"detail": "That already exists."})
    # Update schemas take every field as optional, and a client that sends
    # an explicit null for a required one (title, name...) used to get a 500.
    m = _NOT_NULL_RE.search(text)
    if m:
        logging.getLogger(__name__).warning(
            "NOT NULL violation on %s.%s (%s %s)", m.group(2), m.group(1),
            getattr(request, "method", "?"), getattr(getattr(request, "url", None), "path", "?"))
        return JSONResponse(status_code=400, content={"detail": f"'{m.group(1)}' can't be empty."})
    # An id in the request that names nothing (client_type_id,
    # marking_profile_id, a technique id ...) used to be a 500.
    m = _FK_MISSING_RE.search(text)
    if m:
        logging.getLogger(__name__).warning(
            "FK violation: %s not in %s (%s %s)", m.group(1), m.group(2),
            getattr(request, "method", "?"), getattr(getattr(request, "url", None), "path", "?"))
        return JSONResponse(status_code=400, content={"detail": f"'{m.group(1)}' refers to something that doesn't exist."})
    if _FK_IN_USE_RE.search(text):
        logging.getLogger(__name__).warning("FK violation on delete/update: %s", text.splitlines()[0][:300])
        return JSONResponse(status_code=409, content={"detail": "It's still in use elsewhere, so it can't be removed."})
    raise exc


app.add_exception_handler(IntegrityError, _integrity_conflict)

_TOO_LONG_RE = re.compile(r"value too long for type character varying\((\d+)\)")


async def _data_error(request: Request, exc: DBAPIError):
    """A string longer than its column. Schemas cap most fields, but one
    without a max_length used to surface as a 500; it's the client's input,
    so a 422. (Postgres doesn't name the column in this error.)"""
    m = _TOO_LONG_RE.search(str(getattr(exc, "orig", exc)))
    if m:
        logging.getLogger(__name__).warning(
            "String too long for a varchar(%s) column (%s %s)", m.group(1),
            getattr(request, "method", "?"), getattr(getattr(request, "url", None), "path", "?"))
        return JSONResponse(status_code=422,
                            content={"detail": f"A field is longer than allowed (max {m.group(1)} characters)."})
    raise exc


app.add_exception_handler(DBAPIError, _data_error)  # asyncpg raises it as a bare DBAPIError

# GHSA-h77m-pjqc-5cm3: uploads are served by an authenticated route, never
# a static mount. Since 2.0.0 the only uploads are profile photos, kept in
# the object store; the path is the column value, so the URL didn't change.
# Content-Type comes from the (sniffed, at upload) extension, and the
# response is still an attachment with nosniff (browsers ignore that for
# <img>, so avatars render).
from fastapi import Depends as _h77m_Depends, HTTPException as _h77m_HTTPException
from fastapi.responses import StreamingResponse as _h77m_StreamingResponse
from botocore.exceptions import ClientError as _h77m_ClientError
from auth.dependencies import get_current_user as _h77m_get_current_user
from utils.profile_photos import MIME_BY_EXT as _PHOTO_MIME, photo_key as _photo_key
from utils.uploads import content_disposition_attachment as _content_disposition


@app.get("/uploads/{path:path}", include_in_schema=False, response_class=_h77m_StreamingResponse)
async def _serve_upload(path: str, _user=_h77m_Depends(_h77m_get_current_user)):
    """A profile photo, to any signed-in user (the team picker shows every
    avatar). Anything that isn't a photo key is a 404."""
    key = _photo_key(path)
    if key is None:
        raise _h77m_HTTPException(status_code=404, detail="Not found")
    from utils.storage import storage_service
    try:
        stream = await storage_service.get_file_stream(key)
    except _h77m_ClientError as e:
        if e.response.get("Error", {}).get("Code") not in ("NoSuchKey", "404"):
            logger.warning("Profile photo %s unreadable: %s", key, e)
        raise _h77m_HTTPException(status_code=404, detail="Not found")
    return _h77m_StreamingResponse(stream, media_type=_PHOTO_MIME[os.path.splitext(key)[1]], headers={
        "Content-Disposition": _content_disposition(key.rsplit("/", 1)[1]),
        "X-Content-Type-Options": "nosniff",
        # A changed photo is a new UUID, so the avatar can be cached across
        # reloads; private: the route is auth-gated, never a shared cache.
        "Cache-Control": "private, max-age=86400, immutable",
    })

# Configure CORS
origins = config.cors_origins()
if not config.cors_origins_configured():
    logger.warning("[CORS] CORS_ORIGINS not set — defaulting to localhost only")

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With", "X-Tab-Id"],
    expose_headers=["Content-Disposition", "X-Marking-Warnings", "X-Report-Warning", "X-Report-SHA256", "X-Report-Id", "X-Archive-Root-Digest", "X-Export-Missing-Files", "X-Total-Count"],
)

# Security Center: record successful writes to admin configuration endpoints.
from utils.security_events import AdminAuditMiddleware
app.add_middleware(AdminAuditMiddleware)

# NOTE: `last_active` is intentionally NOT updated per-request anymore. Bumping
# it on any Bearer request made an idle open tab (background polling: notifications,
# refetch intervals, token refresh) look permanently "active/online". It is now
# driven solely by POST /users/me/heartbeat, which the frontend sends only while
# the tab is visible and the user has genuinely interacted recently — so the
# online indicator reflects real activity. See routers/users.py:activity_heartbeat.


# Include routers
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(changelog.router)
app.include_router(upload_limits.router)
app.include_router(help_router.router)
app.include_router(admin.router)
app.include_router(security_center_router.router)
app.include_router(system_status_router.router)
app.include_router(usage_router.router)
app.include_router(usage_router.admin_router)
app.include_router(permissions.router)
app.include_router(engagements.router)
app.include_router(engagements_transfer.router)
app.include_router(findings.router)
app.include_router(scoring.router)
app.include_router(assets.router)
app.include_router(websocket.router)
app.include_router(testcases.router)
app.include_router(calendar.router)
app.include_router(analytics.router)
app.include_router(reports.router)
app.include_router(report_jobs.router)
app.include_router(stats.router)
app.include_router(templates.router)
app.include_router(discussions.router)
app.include_router(evidence.router)
app.include_router(vault.router)
app.include_router(testcase_templates.router)
app.include_router(notes.router)
app.include_router(tags.router)
app.include_router(runbooks.router)
app.include_router(search.router)
app.include_router(attack_graph.router)
app.include_router(chain_links.router)
app.include_router(report_layouts.router)
app.include_router(report_layout_templates.router)
app.include_router(report_docx_templates.router)
app.include_router(engagement_reports.router)
app.include_router(report_blocks.router)
app.include_router(report_content.router)
app.include_router(report_variables.router)
app.include_router(report_themes.router)
app.include_router(marking_profiles.router)
app.include_router(clients.router)
app.include_router(cleanup_artifacts.router)
app.include_router(auth_settings.router)
app.include_router(email_templates.router)
app.include_router(api_tokens.router)
app.include_router(configurable_types.router)
app.include_router(finding_statuses.router)
app.include_router(finding_history.router)
app.include_router(detection_results.router)
app.include_router(template_workflow.router)
app.include_router(page_reminders.router)
app.include_router(template_transfer.router)
app.include_router(template_coverage.router)
app.include_router(template_history_router.router)
app.include_router(template_variables_router.router)
app.include_router(wordlist.router)
app.include_router(notifications.router)
app.include_router(automations.router)
app.include_router(ai.router)
app.include_router(intel.router)
app.include_router(infra.router)
app.include_router(infra_domains.router)
app.include_router(skills.router)
app.include_router(dashboard_widgets.router)
app.include_router(stats_pages.router)
app.include_router(custom_fields.router)
app.include_router(imports_router.router)
app.include_router(plugins_router.router)
app.include_router(spray_router.router)
app.include_router(attack_techniques_router.router)
app.include_router(markdown_images_router.router)
app.include_router(remediation_router.router)
app.include_router(user_preferences_router.router)
app.include_router(setup_checklist_router.router)
app.include_router(saved_views_router.router)

# Acting users' names (created_by_username, ...) on every response that
# declares them, filled from one lookup per request (utils/user_refs.py).
from utils.user_refs import install as _install_user_refs  # noqa: E402
_install_user_refs(app)



@app.get("/", tags=["root"], response_model=RootInfo)
async def root():
    """Root endpoint."""
    return {
        "message": "RedWire API",
        "version": _BUILD_INFO["version"],
        "docs": "/docs"
    }


# Build info computed once at boot. Version comes from backend/version.py;
# git commit and build time come from Docker build args (set in
# scripts/deploy_server.sh). In dev — where the args aren't set — we
# fall back to running `git rev-parse HEAD` against the mounted source.
def _resolve_build_info() -> dict:
    import subprocess
    from version import VERSION as _VER

    commit = os.getenv("GIT_COMMIT") or ""
    if not commit:
        # Best-effort dev fallback. Runs once, in the container's mounted
        # source tree if the repo is bind-mounted (dev compose). Failures
        # are silent — "unknown" is a fine sentinel.
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--short=12", "HEAD"],
                capture_output=True, text=True, timeout=2, cwd="/app",
            )
            if result.returncode == 0:
                commit = result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return {
        "version": _VER,
        "commit": commit or "unknown",
        "build_time": os.getenv("BUILD_TIME") or "unknown",
    }


_BUILD_INFO = _resolve_build_info()


@app.get("/health", tags=["health"], response_model=Health)
async def health_check():
    """Health check endpoint.

    Returns platform + build metadata so an operator (or the admin
    About page) can confirm exactly what's live: semantic version from
    ``version.py``, git commit short SHA from the build args
    (``GIT_COMMIT`` / ``BUILD_TIME`` set in
    ``scripts/deploy_server.sh``), or ``"unknown"`` when the args
    weren't passed (dev without a bind-mounted repo, unusual builds).
    """
    return {
        "status": "healthy",
        "service": "redwire-api",
        **_BUILD_INFO,
    }
