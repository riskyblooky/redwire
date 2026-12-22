"""Document control: this document's reference, version and date, and the
versions issued before it (the engagement's issued reports)."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import PDF, CommonOptions

kind = 'document_control'
label = 'Document control'
description = 'Reference, version and date of this document, and the history of issued versions.'
needs = ('reports',)
formats = (PDF,)
template = 'document_control'


class Options(CommonOptions):
    show_history: bool = Field(True, description='Earlier issued versions.')
    show_issuer: bool = Field(True, description='Who issued each version.')


def prepare(doc, spec) -> dict:
    opts = spec.options
    history = []
    if opts.get('show_history', True):
        for r in doc.extras.get('reports') or []:
            history.append({'version': str(r.get('version') or ''), 'reference': str(r.get('reference') or ''),
                            'date': str(r.get('date') or ''), 'label': str(r.get('label') or ''),
                            'issuer': str(r.get('issuer') or '') if opts.get('show_issuer', True) else ''})
    return {'current': {'version': doc.version, 'reference': doc.reference,
                        'date': doc.generated_on.strftime('%B %d, %Y').replace(' 0', ' ')},
            'history': history}


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    return v.frame(b, template, current=data.get('current') or {}, history=data.get('history') or [],
                   show_issuer=bool(opts.get('show_issuer', True)), above=v.agg_above, below=v.agg_below)
