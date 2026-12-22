"""Theme editor preview: real pages from the paged engine, as images.

``POST /report-themes/preview`` (routers/report_themes.py) sends unsaved
theme values here. A built-in, fictional sample (cover, a summary and a text page, the findings table, one finding
with a figure and a table) is rendered through the real
engine in the same bounded child process every paged render uses, and the
child also rasterises the pages to WebP with pypdfium2. Only images leave
the child: they cannot execute anything, need no PDF viewer in the browser
and look the same everywhere (docs/report-engine-weasyprint.md 8.5).

The sample is plain data (SimpleNamespace stand-ins for the ORM rows), so it
touches no database or object store; the figure is drawn here with Pillow.
"""
from __future__ import annotations

import io
import logging
import os
import tempfile
from types import SimpleNamespace
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

# Small and fast: a preview is about six pages.
PREVIEW_TIMEOUT_S = 60
PREVIEW_MAX_RSS_MB = 450
PREVIEW_MAX_AS_MB = 1400
PREVIEW_DPI = 80
PREVIEW_MAX_PAGES = 6
WEBP_QUALITY = 78

# Theme columns the preview carries over from the request (everything else
# falls back to the renderers' defaults).
PASS_THROUGH = (
    'brand_color', 'font_pair', 'cover_style', 'density', 'advanced',
    'logo_base64', 'logo_scale', 'cover_background_base64', 'cover_title', 'cover_subtitle',
    'page_size', 'show_cover_page', 'show_page_numbers', 'show_page_x_of_y', 'footer_text',
    'header_left', 'header_center', 'header_right', 'footer_left', 'footer_center', 'footer_right',
)


class PreviewTheme(SimpleNamespace):
    """A theme row stand-in: unknown attributes read as None, so the
    renderers fall back to their defaults exactly as for a real row."""

    def __getattr__(self, name):           # only called for missing names
        if name.startswith('__'):
            raise AttributeError(name)
        return None


def preview_theme(values: Mapping[str, Any]) -> PreviewTheme:
    t = PreviewTheme(schema_version=2, show_cover_page=True, show_page_numbers=True,
                     show_page_x_of_y=True, show_evidence_filenames=True,
                     show_risk_overview=False, show_attack_graph=False)
    for key in PASS_THROUGH:
        val = values.get(key)
        if val is not None:
            setattr(t, key, val)
    if t.cover_title is None:
        t.cover_title = 'Internal and external penetration test'
    return t


# ── the sample ──────────────────────────────────────────────────────────────

def _figure_png() -> bytes:
    """A terminal capture, drawn: dark window, a title strip and some lines."""
    from PIL import Image, ImageDraw
    w, h = 1200, 420
    im = Image.new('RGB', (w, h), (15, 20, 30))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, 34], fill=(36, 44, 58))
    for i, c in enumerate(((236, 95, 90), (240, 190, 70), (90, 200, 110))):
        d.ellipse([14 + i * 22, 11, 26 + i * 22, 23], fill=c)
    lines = [((120, 220, 140), '$ certipy find -u j.morgan@northgate.example -vulnerable -stdout'),
             ((200, 208, 218), '[*] Finding certificate templates'),
             ((200, 208, 218), '[*] Found 34 certificate templates'),
             ((200, 208, 218), ''),
             ((200, 208, 218), '  Template Name          : NG-VPN-User'),
             ((200, 208, 218), '  Enrollment Rights      : NORTHGATE\\Domain Users'),
             ((200, 208, 218), '  Enrollee Supplies Subject : True'),
             ((240, 120, 110), '  [!] Vulnerabilities    ESC1 : enrollee supplies subject')]
    y = 56
    for colour, text in lines:
        d.text((24, y), text, fill=colour)
        y += 26
    buf = io.BytesIO()
    im.save(buf, 'PNG')
    return buf.getvalue()


class _SampleStorage:
    """``storage_service`` stand-in that serves the drawn figure only."""
    bucket_name = 'preview'

    def __init__(self, files: dict):
        store = files

        class _S3:
            def download_fileobj(self, bucket, key, fh):
                if key not in store:
                    raise FileNotFoundError(key)
                fh.write(store[key])
        self.s3 = _S3()


def _sample(marking_profile=None) -> dict:
    """Generator keyword arguments for the fictional sample report."""
    from models.report_layout import SectionType

    levels = sorted((getattr(marking_profile, 'levels', None) or []), key=lambda lv: lv.get('rank', 0))
    low = levels[0]['abbreviation'] if levels else None
    high = levels[min(1, len(levels) - 1)]['abbreviation'] if levels else None
    eng = SimpleNamespace(
        id='preview', name='Northgate Logistics 2026', client_name='Northgate Logistics',
        engagement_type='PENETRATION_TEST', default_classification_level=low,
        default_classification_suffix=None, ceiling_classification_level=None,
        last_report_number=None, marking_profile_id=None)
    ca = SimpleNamespace(id='a-1', name='NG-CA01', asset_type='SERVER')
    dc = SimpleNamespace(id='a-2', name='NG-DC01', asset_type='SERVER')
    figure = SimpleNamespace(
        id='ev-1', include_in_report=True, filename='preview-figure', mime_type='image/png',
        description='Certipy, run as a standard user, reports that NG-VPN-User accepts a requester-supplied subject.',
        original_filename='certipy.png', classification_level=None, classification_suffix=None)

    def finding(fid, title, severity, score, status='OPEN', **over):
        base = dict(id=fid, title=title, severity=severity, status=status, category=None,
                    score_model=None, score_inputs=None, cvss_score=score, cvss_vector=None,
                    description='', impact='', steps_to_reproduce='', technical_details='',
                    mitigations='', references='', custom_fields={}, assets=[], evidence=[],
                    classification_level=None, classification_suffix=None)
        base.update(over)
        return SimpleNamespace(**base)

    findings = [
        finding('f-1', 'Any domain user can impersonate a Domain Admin through a certificate template',
                'CRITICAL', 9.9, assets=[ca, dc], evidence=[figure], classification_level=high,
                cvss_vector='CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:H/I:H/A:H',
                description=('The certificate template **NG-VPN-User** lets the requester choose the subject '
                             'name and permits client authentication. Enrolment is open to '
                             '`NORTHGATE\\Domain Users`, so any employee account can request a certificate '
                             'in the name of another user and log on with it.'),
                impact=('Full control of the Northgate Windows domain: every workstation, file share and '
                        'mailbox, with persistent access that survives password resets.'),
                steps_to_reproduce=('1. List vulnerable templates as a standard user.\n'
                                    '2. Request a certificate with an alternative UPN.\n'
                                    '3. Authenticate with it:\n\n'
                                    '```\ncertipy req -u j.morgan@northgate.example -ca NG-CA01-CA \\\n'
                                    '    -template NG-VPN-User -upn administrator@northgate.example\n```'),
                technical_details=('| Setting | Value | Expected |\n|---|---|---|\n'
                                   '| Enrollee supplies subject | Enabled | Disabled |\n'
                                   '| Manager approval | Not required | Required |\n'
                                   '| EKU | Client Authentication | Restricted |'),
                mitigations=('1. Clear **Supply in the request** on the NG-VPN-User template.\n'
                             '2. Restrict enrolment to the VPN users group.\n'
                             '3. Review certificates issued since 1 March and revoke any with a mismatched UPN.')),
        finding('f-2', 'VPN accepts password-only logon for legacy accounts', 'HIGH', 8.1,
                description='Accounts in the legacy group are exempt from the second factor.'),
        finding('f-3', 'SMB signing is not required', 'MEDIUM', 5.9,
                description='Relayed authentication is accepted by 46 servers.'),
        finding('f-4', 'Customer portal still negotiates TLS 1.0', 'LOW', 3.7,
                description='The portal accepts TLS 1.0 and 1.1 handshakes.'),
    ]

    def section(kind, title, content='', page_break=False):
        return SimpleNamespace(section_type=kind, title=title, content=content, page_break_before=page_break,
                               classification_level=None, classification_suffix=None)

    sections = [
        section(SectionType.TEXT, 'Executive summary',
                'An attacker on the internet could take full control of Northgate’s Windows domain within '
                'four hours. We did so from one guessed VPN password, and no alert was raised.\n\n'
                '### What this means for the business\n\n'
                'Someone in the same position could stop warehouse operations, read every mailbox and deploy '
                'ransomware across the estate. Separately, any customer with a portal login can read the '
                'invoices of roughly 18,000 others, which is likely to be reportable personal data.\n\n'
                '### What worked\n\n'
                'DNS filtering stopped data leaving the network within 40 seconds, and application control on '
                'workstations forced the team to change tools twice.'),
        section(SectionType.TEXT, 'Methodology',
                'Testing followed the agreed rules of engagement from 2 to 20 March 2026, from the internet and '
                'from a laptop on the head-office network.\n\n'
                '- External: VPN, customer portal and mail gateway\n'
                '- Internal: Active Directory, file servers and the certificate authority\n'
                '- Social engineering was out of scope\n\n'
                '> All accounts and files created during testing were removed on 21 March.'),
        section(SectionType.FINDINGS, 'Findings', page_break=True),
    ]
    return dict(engagement=eng, sections=sections, findings=findings, testcases=[], cleanup_artifacts=[],
                storage=_SampleStorage({'preview-figure': _figure_png()}), marking_profile=marking_profile)


# ── the child ───────────────────────────────────────────────────────────────

def render_preview_job(job: dict, workdir: str, dpi: int, max_pages: int, fmt: str = 'webp') -> dict:
    """Child entry point: the paged render, then the first pages as WebP
    (or PNG: the block preview)."""
    import pypdfium2 as pdfium
    from utils.reports.paged.worker import render_job
    result = render_job(job, workdir)
    pdf = pdfium.PdfDocument(os.path.join(workdir, result['file']))
    pages = []
    try:
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            try:
                img = page.render(scale=dpi / 72.0).to_pil()
            finally:
                page.close()
            if fmt == 'png':
                name = f'page-{i + 1}.png'
                img.save(os.path.join(workdir, name), 'PNG', optimize=True)
            else:
                name = f'page-{i + 1}.webp'
                img.save(os.path.join(workdir, name), 'WEBP', quality=WEBP_QUALITY, method=4)
            pages.append({'file': name, 'width': img.width, 'height': img.height})
    finally:
        pdf.close()
    return {'pages': pages, 'page_count': result.get('pages') or len(pages)}


def render_preview(values: Mapping[str, Any], marking_profile=None, *,
                   dpi: int = PREVIEW_DPI, max_pages: int = PREVIEW_MAX_PAGES) -> dict:
    """Blocking (call from a worker thread). Returns ``{'pages': [{number,
    width, height, webp (bytes)}], 'page_count', 'render_ms'}``; raises
    ``utils.reports.isolated.RenderError``."""
    import time
    from utils.reports.isolated import Limits, Stats, run
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.job import build_job

    started = time.monotonic()
    sample = _sample(marking_profile)
    gen = PagedReportGenerator(theme=preview_theme(values), **sample)
    gen.author = 'RedWire'
    limits = Limits(timeout_s=PREVIEW_TIMEOUT_S, max_as_mb=PREVIEW_MAX_AS_MB, max_rss_mb=PREVIEW_MAX_RSS_MB,
                    cpu_s=PREVIEW_TIMEOUT_S, max_file_mb=50)
    with tempfile.TemporaryDirectory(prefix='rw-preview-') as workdir:
        job = build_job(gen, workdir)
        out = run(render_preview_job, (job, workdir, int(dpi), int(max_pages)), limits, workdir=workdir,
                  stats=Stats(), timeout_message='The preview took too long to build.',
                  died_message='The preview render stopped before finishing.',
                  too_large_message='The preview used too much memory.')
        pages = []
        for i, p in enumerate(out['pages']):
            name = p['file']
            if name != f'page-{i + 1}.webp':          # only names we wrote
                continue
            with open(os.path.join(workdir, name), 'rb') as fh:
                pages.append({'number': i + 1, 'width': int(p['width']), 'height': int(p['height']),
                              'webp': fh.read()})
    return {'pages': pages, 'page_count': int(out.get('page_count') or len(pages)),
            'render_ms': int((time.monotonic() - started) * 1000)}
