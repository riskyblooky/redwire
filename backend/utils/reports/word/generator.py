"""Word (.docx) report from an uploaded docxtpl template."""

from __future__ import annotations

import io
import logging
import os
from pathlib import Path

from utils.reports.common import _DEFAULTS
from utils.reports.content import build_report_document
from utils.reports.word.context import markdown_image_ids, serialize_report
from utils.reports.word.markdown_docx import markdown_image_key

logger = logging.getLogger(__name__)

# Images embedded into one Word report (evidence + inline markdown images).
# Past the budget an image is left out: evidence keeps its caption, an inline
# image shows its alt text.
DOCX_REPORT_MAX_EMBED_BYTES = int(os.getenv('DOCX_REPORT_MAX_EMBED_BYTES', str(50 * 1024 * 1024)))

STARTER_PATH = Path(__file__).resolve().parents[3] / 'report_templates' / 'docx' / 'starter.docx'


def starter_template_bytes() -> bytes:
    return STARTER_PATH.read_bytes()


class DocxReportGenerator:
    """Builds the report content (``build_report_document``), serializes it
    to the plain template context, fetches the images it uses, and renders
    the template in the isolated render process."""

    # A draft copy: a draft banner at the top and "DRAFT" in the page headers.
    draft = False

    def __init__(self, engagement, sections, findings, testcases, cleanup_artifacts=None, theme=None,
                 storage=None, markdown_image_map=None, marking_profile=None, finding_custom_fields=None,
                 finding_statuses=None, detection_results=None, layout_name=None, client=None,
                 template_bytes: bytes = b'', block_inputs=None):
        self.theme = theme
        self.storage = storage
        self.markdown_image_map = markdown_image_map or {}
        self.template_bytes = template_bytes or starter_template_bytes()
        self.doc = build_report_document(
            engagement, sections, findings, testcases, cleanup_artifacts,
            theme=theme, marking_profile=marking_profile, finding_custom_fields=finding_custom_fields,
            default_title=_DEFAULTS['cover_title'], finding_statuses=finding_statuses,
            detection_results=detection_results,
            **(block_inputs or {}))
        self.finding_statuses = finding_statuses
        self.layout_name = layout_name or ''
        self.client = client
        self._embedded = 0

    def _fetch(self, key):
        """Image bytes from the object store within the embed budget, or None."""
        if not self.storage or not key:
            return None
        try:
            buf = io.BytesIO()
            self.storage.s3.download_fileobj(self.storage.bucket_name, key, buf)
        except Exception as exc:
            logger.warning('Word report: could not fetch image %r: %s', key, exc)
            return None
        raw = buf.getvalue()
        if self._embedded + len(raw) > DOCX_REPORT_MAX_EMBED_BYTES:
            logger.warning('Word report: %r not embedded, over the %d-byte budget', key, DOCX_REPORT_MAX_EMBED_BYTES)
            return None
        self._embedded += len(raw)
        return raw

    def build_payload(self) -> tuple[dict, dict]:
        """(plain context, images) — what the render process receives."""
        images: dict = {}
        evidence_keys: dict = {}
        kinds = {s.kind for s in self.doc.sections}
        # Evidence of the findings and test cases the layout prints.
        owners = (list(self.doc.findings) if 'FINDINGS' in kinds else []) + \
            (list(self.doc.testcases) if 'TESTCASES' in kinds else [])
        for owner in owners:
            for e in owner.evidence:
                if e.is_image and e.storage_key:
                    key = f'ev:{e.id}'
                    if key not in images:
                        raw = self._fetch(e.storage_key)
                        if raw is None:
                            continue
                        images[key] = raw
                    evidence_keys[e.id] = key
        ctx = serialize_report(self.doc, theme=self.theme, layout_name=self.layout_name, client=self.client,
                               finding_statuses=self.finding_statuses, evidence_image_keys=evidence_keys)
        for image_id in sorted(markdown_image_ids(ctx)):
            info = self.markdown_image_map.get(image_id)
            if info and (info.get('content_type') or '').startswith('image/'):
                raw = self._fetch(info.get('storage_key'))
                if raw is not None:
                    images[markdown_image_key(image_id)] = raw
        return ctx, images

    def generate(self) -> bytes:
        from utils.reports.word.render import render_isolated
        ctx, images = self.build_payload()
        return render_isolated(self.template_bytes, ctx, images, draft=self.draft)
