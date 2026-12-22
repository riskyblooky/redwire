"""
seed_defaults.py — single entry point for everything we want present
on a fresh install.

Everything below is idempotent (existence-checked). The point is that an
operator running `docker compose -f docker-compose.dev.yml up` for the first time gets:

  - tags
  - configurable types (asset/engagement/testcase/finding/etc. dropdowns)
  - skill taxonomy (categories + skills)
  - one default report theme
  - one default report layout template
  - the report content library's system items
  - the seven starting layouts (system layout templates, repaired in place)
  - finding templates + testcase templates

The function `seed_all_defaults()` is invoked from main.py's lifespan
right after the admin user and groups/roles are created. Re-runs on
subsequent startups are no-ops.

The bulk template content (`finding_templates` and `testcase_templates`)
still lives in the standalone `seed_templates.py` and
`seed_testcase_templates.py` files so they remain runnable on demand for
developers; this module just re-imports those dicts.
"""

import uuid
from typing import List, Tuple

from sqlalchemy import select, func as sa_func, distinct

from database import AsyncSessionLocal


# ── Tags ──────────────────────────────────────────────────────────────

_DEFAULT_TAGS = [
    {"name": "Vendor Vuln", "color": "#ef4444"},
    {"name": "CVE", "color": "#f97316"},
    {"name": "Zero Day", "color": "#7c3aed"},
    {"name": "Known Exploit", "color": "#dc2626"},
    {"name": "Patch Available", "color": "#10b981"},
    {"name": "Mitigation Available", "color": "#06b6d4"},
    {"name": "Lateral Movement", "color": "#6366f1"},
    {"name": "Data Exfiltration", "color": "#a855f7"},
    {"name": "Persistence", "color": "#ec4899"},
]


async def seed_tags() -> int:
    from models.finding import Tag
    added = 0
    from utils.seed_ledger import SeedLedger
    async with AsyncSessionLocal() as db:
        ledger = await SeedLedger.open(db, "tags", Tag)
        for t in _DEFAULT_TAGS:
            # Tags are unique per (name, entity_type); seeded ones are finding tags.
            key = f'{t.get("entity_type", "finding")}|{t["name"]}'
            if ledger.should_create(key):
                res = await db.execute(select(Tag.id).where(
                    Tag.name == t["name"], Tag.entity_type == t.get("entity_type", "finding")).limit(1))
                if res.scalar_one_or_none() is None:
                    db.add(Tag(**t))
                    added += 1
            ledger.mark(key)
        await ledger.save()
        await db.commit()
    return added


# ── Configurable types ───────────────────────────────────────────────
#
# Single source of truth for the default configurable types. Names for `intel` and `infra`
# categories are intentionally uppercase to match the IntelItemType /
# InfraType enum values stored in the DB.

_DEFAULT_CONFIGURABLE_TYPES = [
    # Client
    {"category": "client", "name": "Organization", "description": "Top-level organization or company", "color": "#6366f1", "is_system": True, "sort_order": 0},
    {"category": "client", "name": "Team",         "description": "Team or department within an organization", "color": "#06b6d4", "sort_order": 1},
    {"category": "client", "name": "Product",      "description": "Product or service line", "color": "#f59e0b", "sort_order": 2},

    # Engagement
    {"category": "engagement", "name": "Internal Penetration Test", "color": "#3b82f6", "is_system": True, "sort_order": 0},
    {"category": "engagement", "name": "External Penetration Test", "color": "#ef4444", "is_system": True, "sort_order": 1},
    {"category": "engagement", "name": "Web Application Test",      "color": "#8b5cf6", "sort_order": 2},
    {"category": "engagement", "name": "Mobile Application Test",   "color": "#06b6d4", "sort_order": 3},
    {"category": "engagement", "name": "Wireless Assessment",       "color": "#f59e0b", "sort_order": 4},
    {"category": "engagement", "name": "Social Engineering",        "color": "#ec4899", "sort_order": 5},
    {"category": "engagement", "name": "Physical Security",         "color": "#78716c", "sort_order": 6},
    {"category": "engagement", "name": "Red Team",                  "color": "#dc2626", "sort_order": 7},
    {"category": "engagement", "name": "Purple Team",               "color": "#7c3aed", "sort_order": 8},
    {"category": "engagement", "name": "Other",                     "color": "#6b7280", "sort_order": 9},

    # Asset
    {"category": "asset", "name": "IP Address",  "color": "#3b82f6", "is_system": True, "sort_order": 0},
    {"category": "asset", "name": "Domain",      "color": "#06b6d4", "sort_order": 1},
    {"category": "asset", "name": "URL",         "color": "#8b5cf6", "sort_order": 2},
    {"category": "asset", "name": "Application", "color": "#f59e0b", "sort_order": 3},
    {"category": "asset", "name": "Server",      "color": "#10b981", "sort_order": 4},
    {"category": "asset", "name": "Network",     "color": "#ec4899", "sort_order": 5},
    {"category": "asset", "name": "Other",       "color": "#6b7280", "sort_order": 6},

    # Test case categories
    {"category": "testcase", "name": "Reconnaissance",        "color": "#3b82f6", "is_system": True, "sort_order": 0},
    {"category": "testcase", "name": "Scanning",              "color": "#06b6d4", "is_system": True, "sort_order": 1},
    {"category": "testcase", "name": "Exploitation",          "color": "#ef4444", "is_system": True, "sort_order": 2},
    {"category": "testcase", "name": "Post-Exploitation",     "color": "#f97316", "is_system": True, "sort_order": 3},
    {"category": "testcase", "name": "Privilege Escalation",  "color": "#a855f7", "is_system": True, "sort_order": 4},
    {"category": "testcase", "name": "Persistence",           "color": "#ec4899", "is_system": True, "sort_order": 5},
    {"category": "testcase", "name": "Lateral Movement",      "color": "#6366f1", "is_system": True, "sort_order": 6},
    {"category": "testcase", "name": "Web Application",       "color": "#14b8a6", "is_system": True, "sort_order": 7},
    {"category": "testcase", "name": "Social Engineering",    "color": "#f59e0b", "is_system": True, "sort_order": 8},
    {"category": "testcase", "name": "Physical",              "color": "#78716c", "is_system": True, "sort_order": 9},
    {"category": "testcase", "name": "Other",                 "color": "#6b7280", "sort_order": 10},

    # Finding categories (OWASP-aligned)
    {"category": "finding", "name": "Broken Access Control",                       "color": "#f97316", "sort_order": 0},
    {"category": "finding", "name": "Cryptographic Failures",                      "color": "#8b5cf6", "sort_order": 1},
    {"category": "finding", "name": "Injection",                                   "color": "#dc2626", "sort_order": 2},
    {"category": "finding", "name": "Security Misconfiguration",                   "color": "#f59e0b", "sort_order": 3},
    {"category": "finding", "name": "Authentication Failures",                     "color": "#ef4444", "sort_order": 4},
    {"category": "finding", "name": "Software and Data Integrity Failures",        "color": "#e11d48", "sort_order": 5},
    {"category": "finding", "name": "Security Logging and Monitoring Failures",    "color": "#0ea5e9", "sort_order": 6},
    {"category": "finding", "name": "Vulnerable and Outdated Components",          "color": "#a855f7", "sort_order": 7},
    {"category": "finding", "name": "Network Security",                            "color": "#06b6d4", "sort_order": 8},
    {"category": "finding", "name": "Web Application",                             "color": "#14b8a6", "sort_order": 9},
    {"category": "finding", "name": "Information Disclosure",                      "color": "#3b82f6", "sort_order": 10},
    {"category": "finding", "name": "Other",                                       "color": "#6b7280", "sort_order": 11},

    # Vault
    {"category": "vault", "name": "Credential", "color": "#ef4444", "is_system": True, "sort_order": 0},
    {"category": "vault", "name": "Key",        "color": "#f59e0b", "is_system": True, "sort_order": 1},
    {"category": "vault", "name": "File",       "color": "#3b82f6", "is_system": True, "sort_order": 2},
    {"category": "vault", "name": "Note",       "color": "#10b981", "is_system": True, "sort_order": 3},

    # Cleanup
    {"category": "cleanup", "name": "SSH Key",    "color": "#f59e0b", "sort_order": 0},
    {"category": "cleanup", "name": "File",       "color": "#3b82f6", "sort_order": 1},
    {"category": "cleanup", "name": "Account",    "color": "#ef4444", "sort_order": 2},
    {"category": "cleanup", "name": "Permission", "color": "#a855f7", "sort_order": 3},
    {"category": "cleanup", "name": "Backdoor",   "color": "#dc2626", "sort_order": 4},
    {"category": "cleanup", "name": "Implant",    "color": "#ec4899", "sort_order": 5},
    {"category": "cleanup", "name": "Other",      "color": "#6b7280", "sort_order": 6},

    # Intel — names match IntelItemType enum (uppercase)
    {"category": "intel", "name": "CVE",      "color": "#ef4444", "is_system": True, "sort_order": 0},
    {"category": "intel", "name": "ADVISORY", "color": "#f59e0b", "is_system": True, "sort_order": 1},
    {"category": "intel", "name": "ARTICLE",  "color": "#3b82f6", "sort_order": 2},
    {"category": "intel", "name": "EXPLOIT",  "color": "#f97316", "sort_order": 3},
    {"category": "intel", "name": "ZINE",     "color": "#a855f7", "sort_order": 4},
    {"category": "intel", "name": "OTHER",    "color": "#6b7280", "sort_order": 5},

    # Infra — names match InfraType enum (uppercase)
    {"category": "infra", "name": "VPS",        "color": "#3b82f6", "is_system": True, "sort_order": 0},
    {"category": "infra", "name": "C2",         "color": "#ef4444", "is_system": True, "sort_order": 1},
    {"category": "infra", "name": "REDIRECTOR", "color": "#f59e0b", "sort_order": 2},
    {"category": "infra", "name": "PROXY",      "color": "#a855f7", "sort_order": 3},
    {"category": "infra", "name": "PHISHING",   "color": "#f97316", "sort_order": 4},
    {"category": "infra", "name": "JUMPBOX",    "color": "#10b981", "sort_order": 5},
    {"category": "infra", "name": "OTHER",      "color": "#6b7280", "sort_order": 6},

    # Runbook (categories of runbooks for organisation)
    {"category": "runbook", "name": "External Pentest",   "color": "#ef4444", "sort_order": 0},
    {"category": "runbook", "name": "Internal Pentest",   "color": "#f97316", "sort_order": 1},
    {"category": "runbook", "name": "Web Application",    "color": "#3b82f6", "sort_order": 2},
    {"category": "runbook", "name": "Mobile Application", "color": "#22c55e", "sort_order": 3},
    {"category": "runbook", "name": "Red Team",           "color": "#dc2626", "sort_order": 4},
    {"category": "runbook", "name": "Social Engineering", "color": "#a855f7", "sort_order": 5},
    {"category": "runbook", "name": "Physical Security",  "color": "#ec4899", "sort_order": 6},
    {"category": "runbook", "name": "Wireless",           "color": "#14b8a6", "sort_order": 7},
    {"category": "runbook", "name": "Cloud",              "color": "#6366f1", "sort_order": 8},
    {"category": "runbook", "name": "Other",              "color": "#6b7280", "sort_order": 9},
]


async def seed_configurable_types() -> int:
    from models.configurable_type import ConfigurableType
    added = 0
    from utils.seed_ledger import SeedLedger
    async with AsyncSessionLocal() as db:
        ledger = await SeedLedger.open(db, "configurable_types", ConfigurableType)
        for ct in _DEFAULT_CONFIGURABLE_TYPES:
            key = f'{ct["category"]}|{ct["name"]}'
            if ledger.should_create(key):
                # limit(1): duplicate rows (possible — no unique constraint)
                # made scalar_one_or_none raise and abort the whole seed.
                res = await db.execute(
                    select(ConfigurableType.id).where(
                        ConfigurableType.category == ct["category"],
                        ConfigurableType.name == ct["name"],
                    ).limit(1)
                )
                if res.scalar_one_or_none() is None:
                    db.add(ConfigurableType(**ct))
                    added += 1
            ledger.mark(key)
        await ledger.save()
        await db.commit()
    return added


async def sync_template_categories_to_configurable_types() -> int:
    """Auto-add any template category that's referenced by an existing
    template but missing from configurable_types."""
    from models.configurable_type import ConfigurableType
    from models.finding_template import FindingTemplate
    from models.testcase_template import TestCaseTemplate

    synced = 0
    async with AsyncSessionLocal() as db:
        for tpl_model, ct_category in [(FindingTemplate, "finding"), (TestCaseTemplate, "testcase")]:
            res = await db.execute(
                select(distinct(tpl_model.category)).where(
                    tpl_model.category.isnot(None),
                    tpl_model.category != "",
                )
            )
            for tpl_cat in [row[0] for row in res.all()]:
                exists = await db.execute(
                    select(ConfigurableType.id).where(
                        ConfigurableType.category == ct_category,
                        ConfigurableType.name == tpl_cat,
                    ).limit(1)
                )
                if exists.scalar_one_or_none() is None:
                    next_order = (await db.execute(
                        select(sa_func.max(ConfigurableType.sort_order)).where(
                            ConfigurableType.category == ct_category
                        )
                    )).scalar() or 0
                    db.add(ConfigurableType(
                        category=ct_category, name=tpl_cat,
                        color="#6b7280", sort_order=next_order + 1,
                    ))
                    synced += 1
        await db.commit()
    return synced


# ── Skills taxonomy ──────────────────────────────────────────────────

_SKILL_TAXONOMY: List[Tuple[Tuple[str, str], List[str]]] = [
    (("Offensive", "#ef4444"), [
        "Web Application Testing",
        "Network Penetration Testing",
        "Wireless Security",
        "Social Engineering",
        "Physical Security",
        "Mobile Application Testing",
        "API Testing",
        "Red Team Operations",
    ]),
    (("Defensive", "#3b82f6"), [
        "Incident Response",
        "Threat Hunting",
        "SIEM / Log Analysis",
        "Malware Analysis",
        "Digital Forensics",
        "Blue Team Operations",
    ]),
    (("Cloud & Infrastructure", "#10b981"), [
        "AWS Security",
        "Azure Security",
        "GCP Security",
        "Kubernetes Security",
        "Container Security",
        "IaC Review (Terraform/CloudFormation)",
    ]),
    (("Compliance & GRC", "#f59e0b"), [
        "PCI DSS",
        "HIPAA",
        "SOC 2",
        "ISO 27001",
        "NIST Framework",
        "Risk Assessment",
    ]),
    (("Development & Scripting", "#8b5cf6"), [
        "Python",
        "Exploit Development",
        "Tool Development",
        "Reverse Engineering",
        "Scripting (Bash/PowerShell)",
        "C/C++",
    ]),
]


async def seed_skill_taxonomy() -> Tuple[int, int]:
    """Seed skill categories + skills if either table is empty.

    Returns (categories_added, skills_added). Skips entirely once at
    least one category exists so admins can curate without us
    re-introducing defaults.
    """
    from models.skill import Skill, SkillCategory
    cats_added = 0
    skills_added = 0
    async with AsyncSessionLocal() as db:
        existing = await db.execute(select(SkillCategory))
        if existing.scalars().first() is not None:
            return (0, 0)

        for idx, ((cat_name, cat_color), skill_names) in enumerate(_SKILL_TAXONOMY):
            cat = SkillCategory(name=cat_name, color=cat_color, sort_order=idx)
            db.add(cat)
            await db.flush()  # populate cat.id
            cats_added += 1
            for sidx, sname in enumerate(skill_names):
                db.add(Skill(category_id=cat.id, name=sname, sort_order=sidx))
                skills_added += 1
        await db.commit()
    return (cats_added, skills_added)


# ── Report theme ─────────────────────────────────────────────────────
#
# The PDF generator falls back to a hardcoded `_DEFAULTS` palette in
# utils/reports/common.py (_DEFAULTS) when no theme is selected. Seeding a default
# row gives operators a starting point they can clone or tweak in the UI.

# Deterministic ID for the system-owned "RedWire Default" theme so
# ``seed_default_report_theme`` can find and repair it on every boot
# without depending on the row order. Refuses deletion at the API layer
# (routers/report_themes.py::delete_report_theme) so an admin can't
# accidentally delete the generator's last-resort fallback.
SYSTEM_REPORT_THEME_ID = "00000000-0000-0000-0000-00000000d347"

_DEFAULT_REPORT_THEME = {
    "name": "RedWire Default",
    "description": "The RedWire look: IBM Plex, a dark cover and the brand red. Clone and tweak from the Themes page.",
    "primary_color":      "#DC2626",
    "secondary_color":    "#1E293B",
    "header_text_color":  "#0F172A",
    "body_text_color":    "#334155",
    "table_header_bg":    "#1E293B",
    "table_header_text":  "#FFFFFF",
    "font_family":        "Helvetica",
    "font_size_body":     10,
    "font_size_heading":  16,
    "show_page_numbers":  True,
    "show_cover_page":    True,
    "cover_title":        "Red Team Assessment Report",
    "footer_text":        "CONFIDENTIAL",
    "page_size":          "letter",
    "is_default":         True,
    "is_system":          True,
    # The new look (paged engine; docs/report-engine-weasyprint.md 8.4). The
    # old colour columns above stay as they were: the ReportLab engine reads
    # them, and utils/reports/tokens.py treats them as "never customised".
    "brand_color":        "#b3202a",
    "font_pair":          "modern",
    "cover_style":        "dark",
    "density":            "normal",
    "advanced":           {},
    "schema_version":     2,
}


async def seed_default_report_theme() -> bool:
    """Ensure the system-owned RedWire Default theme exists.

    Idempotent by fixed id. If the row was deleted (e.g. via a pre-fix
    build that allowed it), re-creates it. If it exists but was renamed
    or non-default, leaves user edits alone but re-pins ``is_system=True``
    so the delete guard still applies. GHSA-3m9c-7f84-9cm2 follow-up.
    """
    from models.report_theme import ReportTheme
    async with AsyncSessionLocal() as db:
        existing_system = await db.execute(
            select(ReportTheme).where(ReportTheme.id == SYSTEM_REPORT_THEME_ID)
        )
        row = existing_system.scalar_one_or_none()
        if row is not None:
            # Re-pin is_system if an old migration reset it. Don't overwrite
            # user edits to name/colors — the delete guard is what matters.
            if not row.is_system:
                row.is_system = True
                await db.commit()
                return True
            return False

        # No system row yet. Might be a legacy install where the seed
        # created a non-system-marked default row with a random id; leave
        # that one alone and just plant the system row alongside it.
        # If it's the ONLY default and the operator edited it, they can
        # keep using it; the system row is a fallback, not a replacement.
        # Only the default if nothing else is: one default theme at most.
        has_default = (await db.execute(
            select(ReportTheme.id).where(ReportTheme.is_default == True).limit(1)  # noqa: E712
        )).scalar_one_or_none() is not None
        db.add(ReportTheme(id=SYSTEM_REPORT_THEME_ID, **{**_DEFAULT_REPORT_THEME, "is_default": not has_default}))
        await db.commit()
    return True


# ── Report layout template ──────────────────────────────────────────

_DEFAULT_LAYOUT_NAME = "Standard Pentest Report"
_DEFAULT_LAYOUT_SECTIONS = [
    {
        "section_type": "text",
        "title": "Executive Summary",
        "content": (
            "**[PLACEHOLDER: replace this with a high-level overview of the engagement, "
            "key findings, and overall risk posture suitable for a non-technical audience.]**\n\n"
            "- Engagement objective\n- Scope at a glance\n- Top risk themes\n- Overall posture rating"
        ),
        "sort_order": 0,
    },
    {
        "section_type": "text",
        "title": "Scope & Methodology",
        "content": (
            "## Scope\n**[PLACEHOLDER: list in-scope assets and any explicit exclusions.]**\n\n"
            "## Methodology\n**[PLACEHOLDER: briefly outline the testing methodology, tools, and frameworks used "
            "(e.g. PTES, OWASP WSTG, MITRE ATT&CK).]**"
        ),
        "sort_order": 1,
    },
    {
        "section_type": "findings",
        "title": "Findings",
        "content": "",
        "sort_order": 2,
    },
    {
        "section_type": "testcases",
        "title": "Test Cases Executed",
        "content": "",
        "sort_order": 3,
    },
    {
        "section_type": "cleanup_artifacts",
        "title": "Cleanup Artifacts",
        "content": "",
        "sort_order": 4,
    },
    {
        "section_type": "text",
        "title": "Conclusion",
        "content": (
            "**[PLACEHOLDER: summarise remediation priorities, recommended next steps, and any follow-up "
            "engagements (retests, focused reviews) the team should consider.]**"
        ),
        "sort_order": 5,
    },
]


async def seed_default_report_layout() -> bool:
    from models.report_layout_template import ReportLayoutTemplate, ReportLayoutTemplateSection
    async with AsyncSessionLocal() as db:
        existing = await db.execute(
            select(ReportLayoutTemplate.id).where(ReportLayoutTemplate.name == _DEFAULT_LAYOUT_NAME).limit(1)
        )
        if existing.scalar_one_or_none() is not None:
            return False
        tpl = ReportLayoutTemplate(
            id=str(uuid.uuid4()),
            name=_DEFAULT_LAYOUT_NAME,
            description="A reasonable baseline layout. Clone from the Reporting Layouts page to customise per engagement.",
        )
        db.add(tpl)
        await db.flush()
        # As blocks (docs/report-engine-weasyprint.md 9.1): the old section
        # list with the parts that used to be implicit made explicit.
        from utils.reports.blocks.legacy import expand_rows, section_type_for
        for i, s in enumerate(expand_rows(_DEFAULT_LAYOUT_SECTIONS)):
            st = section_type_for(s["block_type"])
            db.add(ReportLayoutTemplateSection(
                id=str(uuid.uuid4()),
                template_id=tpl.id,
                block_type=s["block_type"],
                options=s.get("options") or None,
                section_type=st,
                title=s["title"],
                content=s.get("content") or "",
                sort_order=i,
            ))
        await db.commit()
    return True


# ── Report content library (docs/report-engine-weasyprint.md 9.5) ───────

def _severity_definitions_md() -> str:
    """The severity table as the default scoring model defines it (CVSS 3.1
    ranges), worded as the severity definitions block's defaults."""
    from utils.reports.blocks.severity_definitions import DEFINITIONS, SCORE_RANGES
    rows = "\n".join(
        f"| {'Informational' if s == 'INFO' else s.title()} | {SCORE_RANGES[s]} | {DEFINITIONS[s]} |"
        for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"))
    return ("Each finding is rated by its CVSS 3.1 base score, which places it in one of five severities.\n\n"
            "| Severity | CVSS 3.1 score | What it means |\n| --- | --- | --- |\n" + rows)


# (slug, name, description, tags, content). Found by slug, so a manager may
# rename or rewrite one and the next start leaves it alone.
SYSTEM_CONTENT_ITEMS = [
    ("severity-definitions", "Severity definitions",
     "What each severity means, with the CVSS 3.1 score ranges of the default scoring model.",
     ["severity", "method"], _severity_definitions_md),
    ("methodology", "Methodology (starter)",
     "A starting point for the scope and method section. Edit it to describe how your team works.",
     ["method"],
     lambda: (
         "{{ engagement.client }} engaged the assessment team to carry out a {{ engagement.type }} assessment "
         "between {{ engagement.start_date }} and {{ engagement.end_date }}.\n\n"
         "The assessment followed these phases:\n\n"
         "1. **Planning and scoping**: agreeing objectives, targets, rules of engagement and contacts.\n"
         "2. **Reconnaissance**: gathering information about the targets from open sources and active "
         "discovery.\n"
         "3. **Vulnerability discovery**: automated scanning and manual testing for weaknesses.\n"
         "4. **Exploitation**: confirming weaknesses by exploiting them safely, within the agreed rules.\n"
         "5. **Post-exploitation**: assessing what an attacker could reach from each foothold.\n"
         "6. **Reporting**: recording each finding with its evidence, rating and recommended fix.\n\n"
         "Each finding was rated by its severity; the severity definitions explain the ratings.")),
    ("limitations", "Limitations",
     "The usual limits of a time-boxed assessment.",
     ["legal"],
     lambda: (
         "This assessment was carried out over a limited period, against the targets in scope, and reflects "
         "their state at that time. It cannot show that no other weaknesses exist: systems change, new "
         "vulnerabilities are found, and an attacker is not bound by the time, scope or rules of engagement "
         "this assessment observed. Findings should be read as a sample of the risks present, and the "
         "recommendations applied across similar systems, not only those named.")),
    ("confidentiality-notice", "Confidentiality notice",
     "Who may read the report and how it must be handled.",
     ["legal"],
     lambda: (
         "This document contains confidential information about the security of {{ client.name }}'s systems. "
         "It is intended only for the people {{ client.name }} authorises to receive it. Do not copy, "
         "distribute or disclose it, in whole or in part, without {{ client.name }}'s written permission. "
         "If you have received it in error, notify the sender and delete every copy.")),
]


async def add_report_content_items(db) -> int:
    """Add the system library items whose slug is missing (flushed, not
    committed). Idempotent: an item already there, edited or renamed, is
    left as it is; system items cannot be deleted, so none comes back
    against an administrator's wishes."""
    from models.report_content_item import ReportContentItem
    have = set((await db.execute(
        select(ReportContentItem.slug).where(ReportContentItem.slug.is_not(None)))).scalars().all())
    added = 0
    for slug, name, description, tags, content in SYSTEM_CONTENT_ITEMS:
        if slug in have:
            continue
        db.add(ReportContentItem(id=str(uuid.uuid4()), slug=slug, name=name, description=description,
                                 tags=list(tags), content=content(), is_system=True))
        added += 1
    if added:
        await db.flush()
    return added


async def seed_report_content_items() -> int:
    async with AsyncSessionLocal() as db:
        added = await add_report_content_items(db)
        if added:
            await db.commit()
        return added


async def seed_starting_layouts() -> str:
    """The seven starting layouts (utils/reports/starting_layouts.py):
    created when missing, repaired otherwise. After the content library,
    whose items they link."""
    from utils.reports.starting_layouts import ensure_starting_layouts
    async with AsyncSessionLocal() as db:
        result = await ensure_starting_layouts(db)
        await db.commit()
        return result.summary()


# ── Finding + testcase templates ────────────────────────────────────

async def _admin_id(db) -> str | None:
    """First admin user id, or None if no admin exists yet."""
    from models.user import User, UserRole
    res = await db.execute(select(User.id).where(User.role == UserRole.ADMIN).limit(1))
    return res.scalar_one_or_none()


async def seed_finding_templates() -> int:
    """Idempotent — only adds templates whose title isn't already present."""
    from datetime import datetime
    from seed_templates import finding_templates
    from models.finding_template import FindingTemplate
    from models.template_status import TemplateStatus

    async with AsyncSessionLocal() as db:
        admin_id = await _admin_id(db)
        if not admin_id:
            return 0  # admin seed must run first
        added = 0
        from utils.seed_ledger import SeedLedger
        ledger = await SeedLedger.open(db, "finding_templates", FindingTemplate)
        for t in finding_templates:
            if ledger.should_create(t["title"]):
                exists = await db.execute(
                    select(FindingTemplate.id).where(FindingTemplate.title == t["title"]).limit(1)
                )
                if exists.scalar_one_or_none() is None:
                    # Published: the ORM default (DRAFT) would make the library
                    # visible only to the bootstrap admin.
                    db.add(FindingTemplate(**t, created_by=admin_id, status=TemplateStatus.PUBLISHED, published_at=datetime.utcnow()))
                    added += 1
            ledger.mark(t["title"])
        await ledger.save()
        await db.commit()
        return added


async def seed_testcase_templates() -> int:
    from datetime import datetime
    from seed_testcase_templates import testcase_templates
    from models.testcase_template import TestCaseTemplate
    from models.template_status import TemplateStatus

    async with AsyncSessionLocal() as db:
        admin_id = await _admin_id(db)
        if not admin_id:
            return 0
        added = 0
        from utils.seed_ledger import SeedLedger
        ledger = await SeedLedger.open(db, "testcase_templates", TestCaseTemplate)
        for t in testcase_templates:
            if ledger.should_create(t["title"]):
                exists = await db.execute(
                    select(TestCaseTemplate.id).where(TestCaseTemplate.title == t["title"]).limit(1)
                )
                if exists.scalar_one_or_none() is None:
                    db.add(TestCaseTemplate(**t, created_by=admin_id, status=TemplateStatus.PUBLISHED, published_at=datetime.utcnow()))
                    added += 1
            ledger.mark(t["title"])
        await ledger.save()
        await db.commit()
        return added


# ── Orchestrator ────────────────────────────────────────────────────

async def seed_system_widgets() -> int:
    """Built-in dashboard widgets (SYSTEM_WIDGETS) missing from the table."""
    from routers.dashboard_widgets import _seed_system_widgets
    async with AsyncSessionLocal() as db:
        return await _seed_system_widgets(db)


async def seed_all_defaults():
    """Run every seeder in dependency order. Each is idempotent, and each
    runs on its own: one failing (e.g. on unexpected data) used to abort
    every seeder after it."""
    async def _run(name, fn, report):
        try:
            result = await fn()
        except Exception as e:  # noqa: BLE001
            print(f"[seed] WARN: {name} failed: {e}")
            return
        msg = report(result)
        if msg:
            print(f"[seed] {name}: {msg}")

    await _run("tags", seed_tags, lambda n: n and f"+{n}")
    await _run("configurable_types", seed_configurable_types, lambda n: n and f"+{n}")
    await _run("template-category sync", sync_template_categories_to_configurable_types, lambda n: n and f"+{n}")
    await _run("skill taxonomy", seed_skill_taxonomy,
               lambda r: r[0] and f"+{r[0]} categories, +{r[1]} skills")
    await _run("report theme", seed_default_report_theme, lambda ok: ok and "+1 (RedWire Default)")
    await _run("report layout", seed_default_report_layout, lambda ok: ok and f"+1 ({_DEFAULT_LAYOUT_NAME})")
    await _run("report content library", seed_report_content_items, lambda n: n and f"+{n}")
    await _run("starting layouts", seed_starting_layouts, lambda msg: msg)
    await _run("finding templates", seed_finding_templates, lambda n: n and f"+{n}")
    await _run("testcase templates", seed_testcase_templates, lambda n: n and f"+{n}")
    await _run("system widgets", seed_system_widgets, lambda n: n and f"+{n}")
