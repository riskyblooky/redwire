"""The risk overview: overall rating, the severity donut and key figures, a
severity key and exposure by asset, over the findings the report includes.
In a layout with no findings block it is drawn from counts alone (every
finding picked for the report; ``blocks/filters.py``): rating, donut and
figures, no score and no exposure by asset.
It prints when the layout has this block, the report has findings and the
theme's ``show_risk_overview`` is not off (9.1's overlap rule). The test
cases figure prints only when the report holds test cases (some block of
the layout needs them: ``counts.shows_testcases``)."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'risk_overview'
label = 'Risk overview'
description = 'Overall rating, severity chart and key figures, and exposure by asset.'
needs = ('findings',)
formats = (PDF, DOCX, HTML)
template = 'overview'


class Options(CommonOptions):
    show_exposure: bool = Field(True, description='Include the exposure-by-asset chart.')
    show_repeat: bool = Field(False, description="A repeat findings figure: the earlier engagement's findings "
                                                 'still open, re-found or partially fixed.')


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _svg
    ctx = v.ctx
    # In a layout with no findings block the overview is of counts alone
    # (counts.count_only): no exposure chart, which names assets.
    count_only = bool(ctx['counts'].get('count_only'))
    total = ctx['counts']['findings'] if count_only else len(ctx['findings'])
    if not total or not v.show_overview:
        return None
    opts = b.get('options') or {}
    figs = _svgmod.key_figures(ctx)
    rating = figs[0]
    sev_rows = [{'severity': r['severity'].lower(), 'label': r['label'], 'count': r['count']}
                for r in ctx['counts']['severity_rows']]
    exposure = None
    if opts.get('show_exposure', True) and not count_only:
        exposure = _svg(_svgmod.asset_exposure_svg(_svgmod.asset_exposure(ctx), tokens=v.tokens, width=v.width_pt))
    return v.frame(
        b, template,
        rating=rating['value'], rating_sev=rating['severity'].lower(), rating_note=rating['note'],
        tiles=[{'value': f['value'], 'label': f['label'], 'key': f['key']} for f in figs[1:]
               if f['key'] != 'testcases' or ctx['counts'].get('shows_testcases')]
        + ([{'value': str((ctx.get('history') or {}).get('repeat', 0)), 'label': 'Repeat findings', 'key': 'repeat'}]
           if opts.get('show_repeat') else []),
        donut=_svg(_svgmod.severity_donut_svg(ctx['counts']['severity_rows'], total,
                                              tokens=v.tokens, size=104.0)),
        legend=sev_rows, exposure=exposure, above=v.agg_above, below=v.agg_below)
