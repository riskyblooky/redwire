"""Document control: this document's reference, version, date and status
(Draft or Final), and the versions issued before it (the engagement's issued
reports): version, date, status, reference, label, who issued it and the
start of the issued file's SHA-256, so a copy can be checked against the
record; then who reviewed each version (a draft's reviews, a final's
approvals from the draft it followed). A final generated now lists the
approvals of the latest issued draft, which it follows. This document's own
hash can't be printed inside it: it is recorded when the file is saved and
issued."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'document_control'
label = 'Document control'
description = 'Reference, version, date and status of this document, the history of issued versions and their reviews.'
needs = ('reports',)
formats = (PDF, DOCX, HTML)
template = 'document_control'


class Options(CommonOptions):
    show_history: bool = Field(True, description='Earlier issued versions.')
    show_status: bool = Field(True, description='Draft or Final, for this document and each issued version.')
    show_issuer: bool = Field(True, description='Who issued each version.')
    show_reviews: bool = Field(True, description="Who reviewed each version, with their verdict and date "
                                                 "(a final: the approvals of the draft it followed).")
    show_hash: bool = Field(True, description="The first 16 characters of each issued file's SHA-256.")


def _reviews(raw) -> list[dict]:
    return [{'name': str(x.get('name') or ''), 'verdict': str(x.get('verdict') or ''),
             'date': str(x.get('date') or '')} for x in raw or [] if isinstance(x, dict)]


def prepare(doc, spec) -> dict:
    opts = spec.options
    show_status, show_reviews = opts.get('show_status', True), opts.get('show_reviews', True)
    history, reviews = [], []
    if opts.get('show_history', True):
        for r in doc.extras.get('reports') or []:
            version = str(r.get('version') or '')
            history.append({'version': version, 'reference': str(r.get('reference') or ''),
                            'date': str(r.get('date') or ''), 'label': str(r.get('label') or ''),
                            'status': str(r.get('status') or '') if show_status else '',
                            'issuer': str(r.get('issuer') or '') if opts.get('show_issuer', True) else '',
                            'sha256': str(r.get('sha256') or '')[:16] if opts.get('show_hash', True) else ''})
            if show_reviews:
                for rv in _reviews(r.get('reviews')):
                    reviews.append({'version': version or str(r.get('label') or '') or str(r.get('date') or ''),
                                    **rv})
    status = 'Draft' if getattr(doc, 'status', 'FINAL') == 'DRAFT' else 'Final'
    approvals = _reviews(doc.extras.get('draft_approvals')) if show_reviews and status == 'Final' else []
    return {'current': {'version': doc.version, 'reference': doc.reference,
                        'date': doc.generated_on.strftime('%B %d, %Y').replace(' 0', ' '),
                        'status': status if show_status else '',
                        'approved_by': '; '.join(f"{a['name']} ({a['date']})" if a['date'] else a['name']
                                                 for a in approvals)},
            'history': history, 'reviews': reviews}


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    return v.frame(b, template, current=data.get('current') or {}, history=data.get('history') or [],
                   reviews=data.get('reviews') or [],
                   show_status=bool(opts.get('show_status', True)),
                   show_issuer=bool(opts.get('show_issuer', True)), show_hash=bool(opts.get('show_hash', True)),
                   above=v.agg_above, below=v.agg_below)
