"""The reports the accessibility checks run on (docs/report-engine-weasyprint.md
7.5, milestone M12): the golden engagement under each marking profile, a
report holding every block kind with every kind of image, and a letter.

Used two ways:

- by ``tests/test_paged_accessibility.py`` (structure tree, alternative
  text, table headers, heading order, missing glyphs, encryption);
- from the command line, to write the PDFs that veraPDF (PDF/UA-1 profile)
  validates in CI (``.github/workflows/backend-tests.yml``, job ``pdf-ua``)
  and locally::

      cd backend && python -m tests.ua_fixtures /tmp/ua
      docker run --rm -v /tmp/ua:/data verapdf/cli:<pinned> \\
          --flavour ua1 --format text /data

  Run it inside the backend container on the dev stack:
  ``docker compose -f docker-compose.dev.yml exec -T -w /app backend
  python -m tests.ua_fixtures /tmp/ua`` then copy the directory out.

Everything is in memory (SimpleNamespace records, an in-memory object
store); no database, Redis or object store is needed.
"""
from __future__ import annotations

import base64
import io
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from tests.report_factories import _evidence, _finding, _tc, golden_report

# A markdown image id (the editor's uploads are /api/markdown-images/<id>).
MD_IMAGE_ID = "5d0c2f4e-8a7b-4c33-9f00-0000000000a1"
MD_IMAGE_NO_ALT_ID = "5d0c2f4e-8a7b-4c33-9f00-0000000000a2"


def png(w=320, h=200, color=(10, 90, 200)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class Storage:
    """storage_service stand-in: ``s3.download_fileobj``."""

    bucket_name = "b"

    def __init__(self, files):
        store = self
        self.files = files

        class _S3:
            def download_fileobj(self, bucket, key, fh):
                if key not in store.files:
                    raise FileNotFoundError(key)
                fh.write(store.files[key])
        self.s3 = _S3()


def blk(kind, title="", options=None, content="", level=None):
    from utils.reports.blocks import legacy
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content=content, options=options, content_ref_id=None,
                           classification_level=level, classification_suffix=None, page_break_before=False)


def theme(**over):
    base = dict(show_cover_page=True, show_page_numbers=True, show_page_x_of_y=True,
                logo_base64="data:image/png;base64," + base64.b64encode(png(240, 80, (79, 70, 229))).decode(),
                report_reference="RW-UA-1", report_version="1.0")
    base.update(over)
    return SimpleNamespace(**base)


# ── the golden engagement ───────────────────────────────────────────────────

def golden(scheme: str) -> dict:
    return golden_report(scheme)


# ── every block kind ────────────────────────────────────────────────────────

def _world():
    """Findings with evidence (a described screenshot, one with only a file
    name, an attachment) and markdown images (with and without alt text);
    test cases with evidence; an attack chain; techniques; a retest
    baseline; team, assets and issued reports."""
    web = SimpleNamespace(id="as-1", name="web01", asset_type="HOST", identifier="10.0.0.5", in_scope=True)
    dc = SimpleNamespace(id="as-2", name="dc01", asset_type="DOMAIN_CONTROLLER", identifier="10.0.0.10",
                         in_scope=True)
    shot = _evidence(mime_type="image/png", filename="k-shot", original_filename="union-select.png",
                     description="The search page returning the users table")
    bare = _evidence(mime_type="image/png", filename="k-bare", original_filename="error-page.png",
                     description="")
    attach = _evidence(description="Server log", original_filename="access.log", mime_type="text/plain")
    alpha = _finding(
        "SQL injection in search", "CRITICAL", category="Injection", cvss_score=9.8, assets=[web, dc],
        cvss_vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", report_number=1,
        description=("The **q** parameter is concatenated into SQL.\n\n"
                     f"![The error page with the SQL syntax error](/api/markdown-images/{MD_IMAGE_ID})\n\n"
                     f"![](/api/markdown-images/{MD_IMAGE_NO_ALT_ID})\n\n"
                     "| Payload | Result |\n|---|---|\n| `'` | error |\n| `' OR 1=1--` | all rows |\n\n"
                     "### A heading the author wrote\n\nMore text."),
        impact="Full read of the `users` table.", steps_to_reproduce="1. Send `q='`\n2. Observe the error",
        technical_details="```sql\nSELECT * FROM items WHERE name LIKE '%{q}%'\n```",
        mitigations="Use parameterised queries.", references="https://owasp.org/",
        evidence=[shot, bare, attach])
    bravo = _finding("Kerberoastable service account", "HIGH", cvss_score=8.0, assets=[dc], report_number=2,
                     description="SPN set on a user account with a weak password. 日本語のテキスト。",
                     mitigations="Rotate to a gMSA.")
    charlie = _finding("SMB signing not required", "MEDIUM", cvss_score=5.9, assets=[dc],
                       description="Relay is possible.")
    delta = _finding("Missing HSTS", "LOW", cvss_score=3.1, assets=[web], description="No HSTS header.")
    echo = _finding("Verbose server banner", "INFO", status="REMEDIATED", assets=[web],
                    description="The `Server` header discloses the version.")
    findings = [alpha, bravo, charlie, delta, echo]

    tshot = _evidence(mime_type="image/png", filename="k-tshot", original_filename="tgs.png",
                      description="Roasted ticket")
    tbare = _evidence(mime_type="image/png", filename="k-tbare", original_filename="hashcat.png", description="")
    phish = _tc("Phish the helpdesk", category="Initial access", is_executed=True, is_successful=True,
                executed_at=datetime(2026, 12, 1, 9, 5), detection_result="NOT_DETECTED", findings=[alpha],
                description="Send a pretext e-mail.", evidence=[tshot, tbare])
    roast = _tc("Kerberoast the service", category="AD", is_executed=True, is_successful=True,
                executed_at=datetime(2026, 12, 2, 14, 30), detection_result="DETECTED", findings=[bravo],
                steps="Request TGS for SPN accounts.")
    da = _tc("Domain admin", category="AD", is_executed=True, is_successful=False,
             executed_at=datetime(2026, 12, 3, 10, 0), detection_result="PARTIAL")
    testcases = [phish, roast, da]

    cleanup = [SimpleNamespace(
        id="c-1", title="Implant on dc01", artifact_type="FILE", status="PENDING", location="C:\\Windows\\Temp\\a.exe",
        description="Beacon dropped during lateral movement.", assets=[dc], findings=[], testcases=[],
        classification_level=None, classification_suffix=None, cleaned_at=None, cleaned_by=None, notes=None,
        cleanup_notes=None)]

    chain = [{"source_type": "testcase", "source_id": phish.id, "target_type": "finding", "target_id": alpha.id},
             {"source_type": "finding", "source_id": alpha.id, "target_type": "finding", "target_id": bravo.id},
             {"source_type": "finding", "source_id": bravo.id, "target_type": "testcase", "target_id": da.id}]
    edges = [(("testcase", phish.id), ("finding", alpha.id)), (("finding", alpha.id), ("finding", bravo.id)),
             (("finding", bravo.id), ("testcase", da.id))]
    issued = datetime(2026, 11, 20, 12, 0)

    def now(f, status, **kw):
        return {"id": f.id, "status": status, "severity": f.severity, "classification_level": None,
                "classification_suffix": None, "status_changed_at": None, "created_at": datetime(2026, 11, 1),
                "report_number": getattr(f, "report_number", None), "assets": [], "status_changes": [], **kw}
    extras = {
        "techniques": {"finding": {alpha.id: ["T1190"], bravo.id: ["T1558.003"]},
                       "testcase": {phish.id: ["T1566.001"], roast.id: ["T1558.003"], da.id: ["T1003.001"]}},
        "chain": chain,
        "attack_paths": {
            "edges": [{"s": list(s), "t": list(t)} for s, t in edges], "entries": [["testcase", phish.id]],
            "findings": {alpha.id: {"severity": "CRITICAL", "assets": 2}, bravo.id: {"severity": "HIGH", "assets": 1}}},
        "retest": {
            "baselines": [{"id": "base", "label": "", "reference": "RW-UA-1", "version": "0.9", "issued_at": issued,
                           "layout_name": "x", "numbers": {alpha.id: 1, bravo.id: 2}}],
            "findings": {alpha.id: now(alpha, "OPEN"), bravo.id: now(bravo, "CLOSED", status_changed_at=issued
                                                                     + timedelta(days=3))},
        },
        "team": [{"name": "Ada Operator", "role": "Lead", "email": "ada@example.test"},
                 {"name": "Bo Tester", "role": "Operator", "email": "bo@example.test"}],
        "assets": [web, dc],
        "reports": [{"version": "0.9", "reference": "RW-UA-1", "date": "November 20, 2026", "label": "Draft",
                     "issuer": "Ada Operator", "sha256": "ab" * 32}],
    }
    storage = Storage({"k-shot": png(), "k-bare": png(color=(200, 90, 10)), "k-tshot": png(color=(40, 160, 90)),
                       "k-tbare": png(color=(90, 40, 160)), "md": png(color=(120, 120, 20)),
                       "md2": png(color=(20, 120, 120))})
    md_map = {MD_IMAGE_ID: {"storage_key": "md", "content_type": "image/png"},
              MD_IMAGE_NO_ALT_ID: {"storage_key": "md2", "content_type": "image/png", "filename": "error-dialog.png"}}
    return findings, testcases, cleanup, chain, extras, storage, md_map


def _eng(default=None):
    return SimpleNamespace(id="e-ua", name="Op Lantern", client_name="ACME Corp", engagement_type="RED_TEAM",
                           default_classification_level=default, default_classification_suffix=None,
                           ceiling_classification_level=None, last_report_number=2,
                           start_date=datetime(2026, 12, 1), end_date=datetime(2026, 12, 12))


def all_blocks(marked: bool = True) -> dict:
    """Every block kind in one layout, the IC profile on (marks, banner,
    legend), the theme's logo on the cover and in the running header."""
    from tests.report_factories import GOLDEN_PROFILES
    findings, testcases, cleanup, chain, extras, storage, md_map = _world()
    layout = [
        blk("cover", "Cover"),
        blk("contents", "Contents"),
        blk("text", "Executive Summary", content=(
            "ACME engaged us for **two weeks**.\n\n## Scope\n\nThe external estate.\n\n"
            "| Tool | Version |\n|---|---|\n| nmap | 7.94 |\n\n"
            f"![Network diagram of the estate](/api/markdown-images/{MD_IMAGE_ID})")),
        blk("key_facts", "Key facts"),
        blk("risk_overview", "Risk overview"),
        blk("findings_summary", "Findings summary"),
        blk("finding_details", "Findings", {"attack_path": True}),
        blk("retest_results", "Retest results"),
        blk("attack_narrative", "Attack narrative", {"mode": "both"}),
        blk("fix_priorities", "Fixes that break the attack paths"),
        blk("detection_results", "Detection results"),
        blk("attack_coverage", "ATT&CK coverage", {"style": "heatmap"}),
        blk("attack_coverage", "ATT&CK coverage table", {"style": "table", "show_refs": True}),
        blk("test_cases", "Test cases"),
        blk("cleanup", "Cleanup"),
        blk("scope_assets", "Scope"),
        blk("severity_definitions", "Severity definitions"),
        blk("team", "Team"),
        blk("document_control", "Document control"),
    ]
    return dict(engagement=_eng("C" if marked else None), sections=layout, findings=findings, testcases=testcases,
                cleanup_artifacts=cleanup, theme=theme(), storage=storage, markdown_image_map=md_map,
                chain_edges=chain, marking_profile=GOLDEN_PROFILES["ic"] if marked else None,
                block_inputs={"extras": extras})


def letter() -> dict:
    """A retest letter (layout setting kind: letter): letterhead with the
    logo, text, the retest comparison and the summary."""
    findings, testcases, cleanup, chain, extras, storage, md_map = _world()
    layout = [blk("text", "Opening", content="Dear client,\n\nThe retest is complete."),
              blk("retest_results", "Retest results"),
              blk("findings_summary", "Findings", {"severities": ["CRITICAL", "HIGH"]}),
              blk("text", "Closing", content="Yours sincerely,\n\nAda Operator")]
    return dict(engagement=_eng(), sections=layout, findings=findings, testcases=testcases, cleanup_artifacts=[],
                theme=theme(), storage=storage, markdown_image_map=md_map,
                block_inputs={"extras": extras, "layout_settings": {"kind": "letter"}})


def cover_photo() -> dict:
    """The golden report with the theme's photo cover (decoration: a CSS
    background, so an artifact) and no logo."""
    kw = golden("unmarked")
    kw["theme"] = theme(cover_style="image", schema_version=2, logo_base64=None,
                        cover_background_base64="data:image/png;base64,"
                        + base64.b64encode(png(400, 300, (30, 60, 90))).decode())
    return kw


# name → generator keyword arguments
FIXTURES = {
    "golden-unmarked": lambda: golden("unmarked"),
    "golden-ic": lambda: golden("ic"),
    "golden-tlp": lambda: golden("tlp"),
    "all-blocks": lambda: all_blocks(True),
    "all-blocks-unmarked": lambda: all_blocks(False),
    "letter": letter,
    "cover-photo": cover_photo,
}


def generator(name: str, **attrs):
    """A ``PagedReportGenerator`` for fixture ``name`` (attributes such as
    ``draft`` or ``pdf_password`` set after construction)."""
    from utils.reports.paged import PagedReportGenerator
    kw = FIXTURES[name]()
    gen = PagedReportGenerator(**kw)
    for k, v in attrs.items():
        setattr(gen, k, v)
    return gen


def render(name: str, **attrs) -> tuple[bytes, list[str]]:
    """(PDF, problems): what WeasyPrint reported that a validator may not
    (characters no bundled font has, images with no alt text)."""
    gen = generator(name, **attrs)
    pdf = gen.generate()
    res = gen.result or {}
    problems = [f"no bundled font has {', '.join(res['missing_glyphs'])}"] if res.get("missing_glyphs") else []
    if res.get("images_without_alt"):
        problems.append(f"images without alt text: {', '.join(res['images_without_alt'])}")
    return pdf, problems


def write_all(out_dir: str) -> tuple[list[Path], dict]:
    """Every fixture as ``<name>.pdf`` (and the all-blocks report as a
    draft, for the watermark) into ``out_dir``. Returns the files and the
    problems found per file."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written, problems = [], {}
    jobs = [(name, {}) for name in FIXTURES] + [("all-blocks", {"draft": True})]
    for name, attrs in jobs:
        path = out / f"{name}{'-draft' if attrs.get('draft') else ''}.pdf"
        pdf, found = render(name, **attrs)
        path.write_bytes(pdf)
        written.append(path)
        if found:
            problems[path.name] = found
    return written, problems


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m tests.ua_fixtures <output directory>")
    files, problems = write_all(sys.argv[1])
    for p in files:
        print(p)
    for name, found in problems.items():
        print(f"FAIL {name}: {'; '.join(found)}", file=sys.stderr)
    sys.exit(1 if problems else 0)
