"""Who did the work: the engagement's assigned team, with their engagement
role. E-mail addresses only when asked for."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'team'
label = 'Team'
description = "The engagement team: names and roles (and e-mail addresses if you choose)."
needs = ('team',)
formats = (PDF, DOCX, HTML)
template = 'team'


class Options(CommonOptions):
    show_role: bool = Field(True, description="Each person's engagement role.")
    show_email: bool = Field(False, description='E-mail addresses.')


def prepare(doc, spec) -> dict:
    opts = spec.options
    rows = []
    for m in doc.extras.get('team') or []:
        rows.append({'name': str(m.get('name') or ''),
                     'role': str(m.get('role') or '') if opts.get('show_role', True) else '',
                     'email': str(m.get('email') or '') if opts.get('show_email') else ''})
    rows.sort(key=lambda r: r['name'].lower())
    return {'rows': rows}


def build(v, b):
    opts = b.get('options') or {}
    rows = (b.get('data') or {}).get('rows') or []
    if not rows and opts.get('hide_when_empty'):
        return None
    smark = v.marks(b.get('mark', ''), b.get('mark_color', ''))
    return v.frame(b, template, rows=rows, show_role=bool(opts.get('show_role', True)),
                   show_email=bool(opts.get('show_email')), intro=v.rich(b.get('content') or '', smark, level=v.title_level(b)),
                   above=v.agg_above, below=v.agg_below)
