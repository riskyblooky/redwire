"""Up to four headline figures, each computed from what the report includes
or typed in. The repeat findings figure counts the earlier engagement's
findings that this report's findings are linked to as still open, re-found
or partially fixed (docs/finding-history.md). Counts cover only the findings the layout's finding blocks
admit and the test cases a test cases block brings in (the disclosure rule):
a key fact never counts what the report leaves out. In a layout with no
finding block at all, finding counts are of every finding picked for the
report (``blocks/filters.py``): numbers only. A test case figure in a
layout with no block that brings test cases in is left out (it could only
read 0)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'key_facts'
label = 'Key facts'
description = 'Up to four headline figures: counts of findings by severity or status, test case results, or '
description += 'your own.'
needs = ('findings',)
formats = (PDF, DOCX, HTML)
template = 'key_facts'

Figure = Literal['findings', 'critical', 'high', 'medium', 'low', 'info', 'open', 'in_progress', 'remediated',
                 'accepted', 'testcases', 'testcases_executed', 'attacks_succeeded', 'attacks_blocked',
                 'detected', 'missed', 'repeat', 'custom']
FIGURE_LABELS = {
    'findings': 'Findings', 'critical': 'Critical', 'high': 'High', 'medium': 'Medium', 'low': 'Low',
    'info': 'Informational', 'open': 'Open', 'in_progress': 'In progress', 'remediated': 'Remediated',
    'accepted': 'Risk accepted', 'testcases': 'Test cases', 'testcases_executed': 'Executed',
    'attacks_succeeded': 'Attacks succeeded', 'attacks_blocked': 'Attacks blocked', 'detected': 'Detected',
    'missed': 'Not detected', 'repeat': 'Repeat findings', 'custom': '',
}

# Figures that count test cases: printed only when the report holds them.
TESTCASE_FIGURES = frozenset({'testcases', 'testcases_executed', 'attacks_succeeded', 'attacks_blocked',
                              'detected', 'missed'})


class Fact(BaseModel):
    model_config = ConfigDict(extra='forbid')
    figure: Figure = Field(..., description='What to count, or "custom" for a typed value.')
    label: Optional[str] = Field(None, max_length=40, description='Caption under the figure (default: the '
                                                                   "figure's name).")
    value: Optional[str] = Field(None, max_length=24, description='The value, for a custom figure.')

    @model_validator(mode='after')
    def _custom_has_value(self):
        if self.figure == 'custom' and not (self.value or '').strip():
            raise ValueError('a custom figure needs a value')
        if self.figure == 'custom' and not (self.label or '').strip():
            raise ValueError('a custom figure needs a label')
        return self


class Options(CommonOptions):
    facts: list[Fact] = Field(
        default_factory=lambda: [Fact(figure='findings'), Fact(figure='critical'), Fact(figure='high'),
                                 Fact(figure='open')],
        max_length=4, description='One to four figures, in order.')


def figure_value(ctx: dict, figure: str):
    c = ctx['counts']
    sev = c['severity']
    tc = c['testcases']
    grp = c['status_group']
    return {
        'findings': c['findings'], 'critical': sev.get('CRITICAL', 0), 'high': sev.get('HIGH', 0),
        'medium': sev.get('MEDIUM', 0), 'low': sev.get('LOW', 0), 'info': sev.get('INFO', 0),
        'open': grp.get('open', 0), 'in_progress': grp.get('progress', 0),
        'remediated': grp.get('remediated', 0), 'accepted': grp.get('accepted', 0),
        'testcases': tc['total'], 'testcases_executed': tc['executed'], 'attacks_succeeded': tc['passed'],
        'attacks_blocked': tc['failed'], 'detected': tc['detected'], 'missed': tc['missed'],
        # Findings of the client's earlier engagement still open, re-found
        # or partially fixed (blocks/previous_findings.variables).
        'repeat': (ctx.get('history') or {}).get('repeat', 0),
    }.get(figure, 0)


def build(v, b):
    opts = b.get('options') or {}
    tiles = []
    shows_tc = bool(v.ctx['counts'].get('shows_testcases'))
    for fact in opts.get('facts') or []:
        fig = fact.get('figure')
        if fig in TESTCASE_FIGURES and not shows_tc:
            # The report holds no test cases (no block needs them): the
            # figure would always read 0, so it is left out.
            continue
        if fig == 'custom':
            value = fact.get('value') or ''
        else:
            value = str(figure_value(v.ctx, fig))
        tiles.append({'value': value, 'label': fact.get('label') or FIGURE_LABELS.get(fig, ''),
                      'key': fig if fig in ('critical', 'high', 'medium', 'low', 'info') else 'plain'})
    if not tiles and opts.get('hide_when_empty'):
        return None
    return v.frame(b, template, tiles=tiles, above=v.agg_above, below=v.agg_below)
