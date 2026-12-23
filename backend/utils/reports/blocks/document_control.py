"""Document control: this document's reference, version and date, and the
versions issued before it (the engagement's issued reports): version, date,
reference, label, who issued it and the start of the issued file's SHA-256,
so a copy can be checked against the record. This document's own hash can't
be printed inside it: it is recorded when the file is saved and issued."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'document_control'
label = 'Document control'
description = 'Reference, version and date of this document, and the history of issued versions.'
needs = ('reports',)
formats = (PDF, DOCX, HTML)
template = 'document_control'


class Options(CommonOptions):
    show_history: bool = Field(True, description='Earlier issued versions.')
    show_issuer: bool = Field(True, description='Who issued each version.')
    show_hash: bool = Field(True, description="The first 16 characters of each issued file's SHA-256.")


def prepare(doc, spec) -> dict:
    opts = spec.options
    history = []
    if opts.get('show_history', True):
        for r in doc.extras.get('reports') or []:
            history.append({'version': str(r.get('version') or ''), 'reference': str(r.get('reference') or ''),
                            'date': str(r.get('date') or ''), 'label': str(r.get('label') or ''),
                            'issuer': str(r.get('issuer') or '') if opts.get('show_issuer', True) else '',
                            'sha256': str(r.get('sha256') or '')[:16] if opts.get('show_hash', True) else ''})
    return {'current': {'version': doc.version, 'reference': doc.reference,
                        'date': doc.generated_on.strftime('%B %d, %Y').replace(' 0', ' ')},
            'history': history}


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    return v.frame(b, template, current=data.get('current') or {}, history=data.get('history') or [],
                   show_issuer=bool(opts.get('show_issuer', True)), show_hash=bool(opts.get('show_hash', True)),
                   above=v.agg_above, below=v.agg_below)
