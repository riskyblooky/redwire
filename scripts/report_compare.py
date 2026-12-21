#!/usr/bin/env python3
"""Compare the two PDF engines on one report (docs/report-engine-weasyprint.md 10.3).

Renders the same report with ReportLab (the Classic engine) and WeasyPrint
(the new engine), then prints, per engine, the page count, the wall time and
the peak resident memory, and between them:

- the marks inventory differences (every portion mark, attributed to what it
  marks: tests/marking_inventory.py, the same helpers as the marking gate),
  with the differences allowed by design labelled;
- the classification banner count on every page;
- content strings (titles, captions, asset names, field openings from the
  report's content model) found in one engine's text and not the other's,
  and the words only one engine prints;

and writes PDFs, a report.json and side-by-side contact sheets of the page
images (Classic left, new right; pypdfium2) to the output directory.

A developer tool for the dev stack. It reads the database but never writes
to it: generation runs the real request path (routers/reports.py) with the
activity log and event bus switched off, inside a session that is rolled
back. It does not save or issue anything.

Usage (from the repository root; scripts/ is mounted read-only at /scripts):

    # One engagement, by name or id; layout / theme / marking profile by name
    # or id (default: the engagement's first layout, the default theme, the
    # engagement's marking profile; --marking-profile none turns marking off).
    docker compose -f docker-compose.dev.yml exec -T -e PYTHONPATH=/app -w /app backend \\
        python /scripts/report_compare.py --engagement test123 \\
        [--layout "Main"] [--theme "RedWire Default"] [--marking-profile "IC"] [--final] \\
        [--out /tmp/report_compare]

    # The golden fixtures (tests/report_factories.golden_report), no database.
    docker compose -f docker-compose.dev.yml exec -T -e PYTHONPATH=/app -w /app backend \\
        python /scripts/report_compare.py --golden all

    # Copy the results out of the container.
    docker compose -f docker-compose.dev.yml cp backend:/tmp/report_compare ./report_compare

Memory: "peak" is this process's high-water resident memory during the run
(reset before each run through /proc/self/clear_refs), so for ReportLab,
which renders in-process, peak minus "base" is what the render added. The
new engine renders in a separate bounded child process: its "child peak" is
that process's own high-water mark, which is what counts against
PDF_RENDER_MAX_RSS_MB.

Exit status: 0 when the reports compare cleanly (no unexpected marks
difference, no banner-count difference, no content string missing from the
new engine), 1 otherwise, 2 on a usage error.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

REPORTLAB, WEASYPRINT = 'reportlab', 'weasyprint'
ENGINES = (REPORTLAB, WEASYPRINT)
LABEL = {REPORTLAB: 'Classic (ReportLab)', WEASYPRINT: 'New (WeasyPrint)'}


# ── measuring ───────────────────────────────────────────────────────────────

def _status_mb(key: str) -> Optional[float]:
    try:
        with open('/proc/self/status') as fh:
            for line in fh:
                if line.startswith(key + ':'):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return None


def _reset_peak() -> bool:
    """Reset VmHWM to the current RSS (Linux 4.0+)."""
    try:
        with open('/proc/self/clear_refs', 'w') as fh:
            fh.write('5')
        return True
    except OSError:
        return False


@dataclass
class Run:
    engine: str
    pdf: bytes = b''
    seconds: float = 0.0
    base_mb: Optional[float] = None
    peak_mb: Optional[float] = None
    child_peak_mb: Optional[int] = None
    error: Optional[str] = None
    doc: object = None
    pages: list = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)


def run_engine(engine: str, gen) -> Run:
    """Render with one generator, timed and measured. Blocking."""
    from tests.report_factories import pdf_pages_text
    run = Run(engine=engine, doc=gen.doc)
    run.base_mb = _status_mb('VmRSS')
    reset = _reset_peak()
    t0 = time.perf_counter()
    try:
        out = gen.generate()
        run.pdf = out.getvalue() if hasattr(out, 'getvalue') else out
    except Exception as exc:  # report it, compare what there is
        run.error = f'{exc.__class__.__name__}: {exc}'
    run.seconds = time.perf_counter() - t0
    run.peak_mb = _status_mb('VmHWM') if reset else None
    stats = getattr(gen, 'stats', None)
    if stats is not None:
        run.child_peak_mb = stats.peak_rss_mb
    if run.pdf:
        run.pages = pdf_pages_text(run.pdf)
    return run


# ── what to render ──────────────────────────────────────────────────────────

def golden_generators(scheme: str) -> dict:
    from tests.report_factories import golden_report
    from utils.reports import PDFReportGenerator
    from utils.reports.paged import PagedReportGenerator
    return {REPORTLAB: PDFReportGenerator(**golden_report(scheme)),
            WEASYPRINT: PagedReportGenerator(**golden_report(scheme))}


async def _pick(db, model, ref: Optional[str], *where, label: str):
    """A row by id, else by exact name (case-insensitive); None when ref is None."""
    from sqlalchemy import func, select
    if ref is None:
        return None
    row = (await db.execute(select(model).where(model.id == ref, *where))).scalar_one_or_none()
    if row:
        return row
    rows = (await db.execute(select(model).where(func.lower(model.name) == ref.lower(), *where))).scalars().all()
    if len(rows) > 1:
        raise SystemExit(f'{len(rows)} {label}s are named {ref!r}: pass the id.')
    if not rows:
        raise SystemExit(f'No {label} {ref!r}.')
    return rows[0]


async def engagement_runs(args) -> tuple[dict, dict]:
    """Build both generators through the real request path, then render them
    (inside the session, which is rolled back afterwards)."""
    from sqlalchemy import select
    import routers.reports as rr
    import utils.collaboration as collab
    from database import AsyncSessionLocal, engine as db_engine
    from models.engagement import Engagement
    from models.marking_profile import MarkingProfile
    from models.report_layout import ReportLayout
    from models.report_theme import ReportTheme
    from models.user import User
    from schemas.report import ReportConfiguration
    from utils.event_bus import event_bus

    db_engine.echo = False                 # SQL_ECHO in dev: keep the output readable
    captured: dict = {}

    async def _capture(generator):
        captured['generator'] = generator
        return b'%PDF-1.4 placeholder'

    async def _nothing(*_a, **_k):
        return None

    # No activity log, no event, no render: only the generator is wanted.
    rr._render = _capture
    rr._render_isolated = _capture
    collab.create_activity_log = _nothing
    event_bus.emit = _nothing

    async with AsyncSessionLocal() as db:
        try:
            eng = await _pick(db, Engagement, args.engagement, label='engagement')
            if args.layout:
                layout = await _pick(db, ReportLayout, args.layout, ReportLayout.engagement_id == eng.id,
                                     label='layout')
            else:
                layout = (await db.execute(select(ReportLayout).where(ReportLayout.engagement_id == eng.id)
                                           .order_by(ReportLayout.created_at, ReportLayout.id).limit(1))
                          ).scalar_one_or_none()
                if not layout:
                    raise SystemExit(f'Engagement {eng.name!r} has no report layout.')
            theme = await _pick(db, ReportTheme, args.theme, label='theme')
            if args.marking_profile and args.marking_profile.lower() == 'none':
                profile_id = '_off'            # matches no profile: marking off
            else:
                profile = await _pick(db, MarkingProfile, args.marking_profile, label='marking profile')
                profile_id = profile.id if profile else None
            user = (await db.execute(select(User).where(User.role == 'admin', User.is_active.is_(True))
                                     .order_by(User.created_at).limit(1))).scalar_one_or_none()
            if not user:
                raise SystemExit('No active admin user to generate as.')
            meta = {'engagement': eng.name, 'engagement_id': eng.id, 'layout': layout.name,
                    'theme': theme.name if theme else '(default)', 'marking_profile': args.marking_profile
                    or '(engagement\'s)', 'draft': not args.final}
            runs = {}
            for engine in ENGINES:
                config = ReportConfiguration(engagement_id=eng.id, layout_id=layout.id, report_format='pdf',
                                             pdf_engine=engine, theme_id=theme.id if theme else None,
                                             marking_profile_id=profile_id, draft=not args.final)
                captured.clear()
                await rr._do_generate_report(config, db, user)
                gen = captured['generator']
                gen.author = user.full_name or user.username
                runs[engine] = await asyncio.to_thread(run_engine, engine, gen)
            return meta, runs
        finally:
            await db.rollback()


# ── comparing ───────────────────────────────────────────────────────────────

def _sq(s: str) -> str:
    return re.sub(r'\s+', '', s or '')


def _plain(md: str) -> str:
    """Markdown / HTML reduced to the text a reader sees (roughly)."""
    s = re.sub(r'<(script|style)\b.*?</\1>', ' ', md or '', flags=re.S | re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', s)           # images
    s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)        # links: their text
    s = re.sub(r'```.*?```', ' ', s, flags=re.S)           # code blocks (wrapped differently)
    s = re.sub(r'^\s*(?:[-*+]|\d+[.)])\s+', ' ', s, flags=re.M)   # list markers (drawn, not always text)
    return ' '.join(s.split())


def _opening(md: str, words: int = 5) -> str:
    """The first few words of a field's first line or list item: enough to
    find it, short enough not to cross a list number or a line break."""
    for line in _plain_lines(md):
        w = line.split()
        if len(w) >= 2:
            return ' '.join(w[:words])
    return ''


def _plain_lines(md: str) -> list[str]:
    s = re.sub(r'<(script|style)\b.*?</\1>', '\n', md or '', flags=re.S | re.I)
    s = re.sub(r'```.*?```', '\n', s, flags=re.S)
    return [_plain(line) for line in re.split(r'\n|<[^>]+>', s) if _plain(line)]


def _key(s: str) -> str:
    """Letters and digits only, lower case: what both engines' text layers
    agree on whatever the spacing, quotes, hyphenation or line breaks."""
    return re.sub(r'[^0-9a-z]+', '', (s or '').lower())


def content_strings(doc) -> list[tuple[str, str]]:
    """(what, text) the report must print, from the content model."""
    out = []
    for s in doc.sections:
        out.append(('section title', s.title))
        if s.kind == 'TEXT':
            first = _opening(s.content)
            if len(first) >= 12:
                out.append((f'section "{s.title}" text', first))
    for f in doc.findings:
        out.append((f'{f.ref} title', f.title))
        for a in f.assets:
            out.append((f'{f.ref} asset', a.name))
        for fld in f.fields:
            first = _opening(fld.markdown)
            if len(first) >= 12:
                out.append((f'{f.ref} {fld.label}', first))
        for e in f.evidence:
            if e.description:
                out.append((f'{f.ref} evidence caption', e.description[:60]))
    for t in doc.testcases:
        out.append(('test case', t.title))
    for c in doc.cleanup:
        out.append(('cleanup', c.title))
    seen, uniq = set(), []
    for what, text in out:
        if text and (what, text) not in seen:
            seen.add((what, text))
            uniq.append((what, text))
    return uniq


STRIP_NOTE = 'strip placement (attributed by the text after it; see the per-mark counts)'

_WORD = re.compile(r'[A-Za-z][A-Za-z0-9\'-]{3,}')


def compare(runs: dict) -> dict:
    from tests.marking_inventory import ALLOWED_DIFFERENCES, inventory_diff, marks_inventory
    rl, pg = runs[REPORTLAB], runs[WEASYPRINT]
    res: dict = {'engines': {}}
    for r in (rl, pg):
        res['engines'][r.engine] = {
            'pages': r.page_count, 'seconds': round(r.seconds, 2), 'bytes': len(r.pdf),
            'base_rss_mb': round(r.base_mb or 0), 'peak_rss_mb': round(r.peak_mb or 0) if r.peak_mb else None,
            'child_peak_rss_mb': r.child_peak_mb, 'error': r.error}
    if not (rl.pdf and pg.pdf):
        return res
    doc = pg.doc

    # Marks inventory.
    if doc.marking is not None and doc.banner is not None:
        inv = {r.engine: marks_inventory(r.pdf, r.doc) for r in (rl, pg)}
        diffs = inventory_diff(inv[REPORTLAB], inv[WEASYPRINT])
        by_mark = {e: Counter(m for _, m, _ in v) for e, v in inv.items()}
        res['marks'] = {
            'counts': {e: len(v) for e, v in inv.items()},
            # Every token of each mark, wherever it is: a mark the new engine
            # prints fewer times than Classic is worth a look.
            'by_mark': {m: {e: by_mark[e].get(m, 0) for e in ENGINES}
                        for m in sorted(set(by_mark[REPORTLAB]) | set(by_mark[WEASYPRINT]))},
            'differences': [{'side': s, 'portion': p, 'mark': m,
                             'allowed': ALLOWED_DIFFERENCES.get((s, p)) or (
                                 # A mark strip is attributed to the text after
                                 # it: the same strip at the end of one card
                                 # reads as the next card's in one engine and
                                 # as nothing (a page break follows) in the
                                 # other. The per-mark counts cover them.
                                 STRIP_NOTE if p.startswith('strip:') else None)}
                            for s, p, m in diffs],
        }
        # Banner on every page.
        banner = _sq(doc.banner.text)
        res['banners'] = {r.engine: [_sq(t).count(banner) for t in r.pages] for r in (rl, pg)}
    else:
        res['marks'] = None
        res['banners'] = None

    # Content strings.
    text = {r.engine: _key(' '.join(r.pages)) for r in (rl, pg)}
    missing = []
    for what, s in content_strings(doc):
        key = _key(s)
        if not key:
            continue
        present = {e: key in text[e] for e in ENGINES}
        if present[REPORTLAB] != present[WEASYPRINT] or not any(present.values()):
            missing.append({'what': what, 'text': s, **{e: present[e] for e in ENGINES}})
    res['content'] = missing
    words = {r.engine: Counter(w.lower() for t in r.pages for w in _WORD.findall(t)) for r in (rl, pg)}
    res['words_only_in'] = {
        e: sorted((w for w in words[e] if w not in words[o]), key=lambda w: -words[e][w])[:40]
        for e, o in ((REPORTLAB, WEASYPRINT), (WEASYPRINT, REPORTLAB))}
    return res


def verdict(res: dict) -> list[str]:
    """What makes the comparison fail (exit 1)."""
    out = []
    for e, info in res['engines'].items():
        if info['error']:
            out.append(f'{LABEL[e]} failed: {info["error"]}')
    if res.get('marks'):
        bad = [d for d in res['marks']['differences'] if not d['allowed']]
        if bad:
            out.append(f'{len(bad)} unexpected marks difference(s)')
        fewer = [m for m, n in res['marks']['by_mark'].items() if n[WEASYPRINT] < n[REPORTLAB]]
        if fewer:
            out.append(f'the new engine prints fewer {", ".join(fewer)} marks')
    if res.get('banners'):
        for e, counts in res['banners'].items():
            short = [i + 1 for i, n in enumerate(counts) if n < 2]
            if short:
                out.append(f'{LABEL[e]}: pages without a banner top and bottom: {short}')
    lost = [c for c in res.get('content') or [] if c[REPORTLAB] and not c[WEASYPRINT]]
    if lost:
        out.append(f'{len(lost)} content string(s) missing from the new engine')
    return out


# ── output ──────────────────────────────────────────────────────────────────

def contact_sheets(runs: dict, out_dir: str, stem: str, dpi: int = 40, rows_per_sheet: int = 8) -> list[str]:
    """Pages side by side (Classic left, new right), rows_per_sheet pages a
    sheet, as PNG."""
    import pypdfium2 as pdfium
    from PIL import Image, ImageDraw

    def render(pdf):
        doc = pdfium.PdfDocument(pdf)
        try:
            return [doc[i].render(scale=dpi / 72).to_pil().convert('RGB') for i in range(len(doc))]
        finally:
            doc.close()

    imgs = {e: render(runs[e].pdf) if runs[e].pdf else [] for e in ENGINES}
    n = max(len(v) for v in imgs.values()) if imgs else 0
    if not n:
        return []
    w = max(i.width for v in imgs.values() for i in v)
    h = max(i.height for v in imgs.values() for i in v)
    gap, head, label_w = 12, 26, 44
    files = []
    for start in range(0, n, rows_per_sheet):
        rows = range(start, min(n, start + rows_per_sheet))
        sheet = Image.new('RGB', (label_w + 2 * w + 3 * gap, head + len(rows) * (h + gap) + gap), (64, 64, 72))
        d = ImageDraw.Draw(sheet)
        for col, e in enumerate(ENGINES):
            d.text((label_w + gap + col * (w + gap), 7), f'{LABEL[e]}: {len(imgs[e])} pages', fill=(255, 255, 255))
        for r, i in enumerate(rows):
            y = head + r * (h + gap)
            d.text((8, y + 4), str(i + 1), fill=(255, 255, 255))
            for col, e in enumerate(ENGINES):
                x = label_w + gap + col * (w + gap)
                if i < len(imgs[e]):
                    sheet.paste(imgs[e][i], (x, y))
                else:
                    d.rectangle((x, y, x + w - 1, y + h - 1), outline=(120, 120, 130))
        path = os.path.join(out_dir, f'{stem}_sheet{start // rows_per_sheet + 1:02d}.png')
        sheet.save(path, optimize=True)
        files.append(path)
    return files


def print_report(title: str, meta: dict, res: dict, sheets: list[str]) -> None:
    print(f'\n=== {title} ===')
    for k, v in meta.items():
        print(f'  {k}: {v}')
    print(f'\n  {"engine":22} {"pages":>5} {"time s":>7} {"base MB":>8} {"peak MB":>8} {"child peak MB":>14} {"size KB":>8}')
    for e in ENGINES:
        i = res['engines'][e]
        print(f'  {LABEL[e]:22} {i["pages"]:>5} {i["seconds"]:>7.2f} {i["base_rss_mb"]:>8} '
              f'{i["peak_rss_mb"] if i["peak_rss_mb"] is not None else "-":>8} '
              f'{i["child_peak_rss_mb"] if i["child_peak_rss_mb"] is not None else "-":>14} {i["bytes"] // 1024:>8}')
        if i['error']:
            print(f'    ERROR: {i["error"]}')
    marks = res.get('marks')
    if marks is None:
        print('\n  Marks: the report is unmarked (no inventory).')
    elif marks:
        print(f'\n  Marks inventory: {marks["counts"][REPORTLAB]} tokens (Classic), '
              f'{marks["counts"][WEASYPRINT]} (new); differences by (portion, mark):')
        if not marks['differences']:
            print('    none')
        strips = [d for d in marks['differences'] if d['allowed'] == STRIP_NOTE]
        for d in marks['differences']:
            if d['allowed'] == STRIP_NOTE:
                continue
            why = f'allowed: {d["allowed"]}' if d['allowed'] else 'UNEXPECTED'
            print(f'    {d["side"]:15} {d["portion"]:45} {d["mark"]:12} {why}')
        if strips:
            sides = Counter(d['side'] for d in strips)
            print(f'    + {len(strips)} {STRIP_NOTE}: ' + ', '.join(f'{n} {s}' for s, n in sorted(sides.items()))
                  + ' (all in the JSON report)')
        print('  Tokens per mark (Classic / new): ' + ', '.join(
            f'{m} {n[REPORTLAB]} / {n[WEASYPRINT]}' for m, n in marks['by_mark'].items()))
    if res.get('banners'):
        print('\n  Banner count per page (Classic / new):')
        rl, pg = res['banners'][REPORTLAB], res['banners'][WEASYPRINT]
        for i in range(max(len(rl), len(pg))):
            a = rl[i] if i < len(rl) else '-'
            b = pg[i] if i < len(pg) else '-'
            flag = '' if (a == '-' or a >= 2) and (b == '-' or b >= 2) else '   < 2'
            print(f'    p{i + 1:<3} {a!s:>3} / {b!s:<3}{flag}')
    if 'content' in res:
        print('\n  Content strings in one engine only (or neither):')
        if not res['content']:
            print('    none')
        for c in res['content']:
            where = ('Classic only' if c[REPORTLAB] else 'new only') if c[REPORTLAB] != c[WEASYPRINT] else 'neither'
            print(f'    {where:12} {c["what"]}: {c["text"]!r}')
        for e in ENGINES:
            words = res['words_only_in'][e]
            print(f'\n  Words only {LABEL[e]} prints ({len(words)} shown): {", ".join(words) or "none"}')
    if sheets:
        print('\n  Contact sheets:')
        for s in sheets:
            print(f'    {s}')
    problems = verdict(res)
    print('\n  Verdict: ' + ('clean' if not problems else 'DIFFERENCES: ' + '; '.join(problems)))


def write_outputs(out_dir: str, stem: str, title: str, meta: dict, runs: dict, res: dict) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    for e in ENGINES:
        if runs[e].pdf:
            with open(os.path.join(out_dir, f'{stem}_{e}.pdf'), 'wb') as fh:
                fh.write(runs[e].pdf)
    sheets = contact_sheets(runs, out_dir, stem)
    with open(os.path.join(out_dir, f'{stem}_report.json'), 'w') as fh:
        json.dump({'title': title, 'meta': meta, **res, 'contact_sheets': sheets, 'problems': verdict(res)},
                  fh, indent=2, default=str)
    return sheets


def _stem(s: str) -> str:
    return re.sub(r'[^A-Za-z0-9._-]+', '_', s).strip('_')[:60] or 'report'


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument('--engagement', help='engagement name or id')
    what.add_argument('--golden', choices=['ic', 'tlp', 'unmarked', 'all'], help='the golden fixtures')
    p.add_argument('--layout', help='report layout name or id (default: the engagement\'s first)')
    p.add_argument('--theme', help='report theme name or id (default: the default theme)')
    p.add_argument('--marking-profile', help='marking profile name or id, or "none" (default: the engagement\'s)')
    p.add_argument('--final', action='store_true', help='no DRAFT watermark')
    p.add_argument('--out', default='/tmp/report_compare', help='output directory (default %(default)s)')
    args = p.parse_args(argv)

    if os.environ.pop('PDF_ENGINE_FORCE', None):
        print('note: PDF_ENGINE_FORCE is set; ignored here so both engines run', file=sys.stderr)
    os.makedirs(args.out, exist_ok=True)
    failed = False
    if args.golden:
        for scheme in (['ic', 'tlp', 'unmarked'] if args.golden == 'all' else [args.golden]):
            gens = golden_generators(scheme)
            runs = {e: run_engine(e, gens[e]) for e in ENGINES}
            res = compare(runs)
            meta = {'fixture': f'golden_report({scheme!r})'}
            stem = f'golden_{scheme}'
            sheets = write_outputs(args.out, stem, stem, meta, runs, res)
            print_report(f'Golden fixture: {scheme}', meta, res, sheets)
            failed |= bool(verdict(res))
    else:
        meta, runs = asyncio.run(engagement_runs(args))
        res = compare(runs)
        stem = _stem(f'{meta["engagement"]}_{args.marking_profile or "engagement-profile"}')
        sheets = write_outputs(args.out, stem, meta['engagement'], meta, runs, res)
        print_report(f'Engagement: {meta["engagement"]}', meta, res, sheets)
        failed = bool(verdict(res))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
