"""What each severity means: a table of severities with their score range
and definition, after optional text of the block's own."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions
from utils.reports.blocks.filters import SEVERITIES

kind = 'severity_definitions'
label = 'Severity definitions'
description = 'A table explaining each severity rating and its score range.'
needs = ()
formats = (PDF, DOCX, HTML)
template = 'severity_definitions'

Severity = Literal['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']
# CVSS 3.1 qualitative ranges (the default scoring model).
SCORE_RANGES = {'CRITICAL': '9.0 – 10.0', 'HIGH': '7.0 – 8.9', 'MEDIUM': '4.0 – 6.9', 'LOW': '0.1 – 3.9',
                'INFO': '0.0'}
DEFINITIONS = {
    'CRITICAL': 'Can be exploited now with little effort and leads to full compromise of systems or data. '
                'Fix immediately.',
    'HIGH': 'Likely to be exploited and to cause serious harm, such as access to sensitive data or privileged '
            'accounts. Fix as a priority.',
    'MEDIUM': 'Can be exploited under some conditions, or with limited impact. Fix in the normal course of work.',
    'LOW': 'Little direct impact, or hard to exploit. Worth fixing as part of hardening.',
    'INFO': 'No direct risk: an observation or a point of good practice.',
}


class Options(CommonOptions):
    severities: list[Severity] = Field(list(SEVERITIES), min_length=1, max_length=5,
                                       description='Severities listed, in order.')
    show_scores: bool = Field(True, description='The score range column (CVSS 3.1 ranges).')
    definitions: dict[Severity, Annotated[str, StringConstraints(max_length=500)]] = Field(
        {}, description='Your own wording for a severity, replacing the default.')

    @field_validator('severities')
    @classmethod
    def _dedupe(cls, v):
        return list(dict.fromkeys(v))


def build(v, b):
    opts = b.get('options') or {}
    own = opts.get('definitions') or {}
    rows = [{'severity': s.lower(), 'label': 'Informational' if s == 'INFO' else s.title(),
             'range': SCORE_RANGES[s], 'text': (own.get(s) or DEFINITIONS[s])}
            for s in opts.get('severities') or SEVERITIES if s in SEVERITIES]
    smark = v.marks(b.get('mark', ''), b.get('mark_color', ''))
    return v.frame(b, template, rows=rows, show_scores=bool(opts.get('show_scores', True)),
                   intro=v.rich(b.get('content') or '', smark, level=v.title_level(b)), above=v.agg_above, below=v.agg_below)
