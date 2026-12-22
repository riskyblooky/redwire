import { describe, expect, it } from 'vitest';
import {
    DEFAULT_BUNDLE_CHOICES, buildBundle, effectiveExtras, isJobFormat, jobStatusText, jobsPollInterval,
    layoutForTemplate, newlyFinished, primaryFile, type ReportJob, type ReportJobFile, type ReportJobState,
} from '../report-jobs';

const file = (n: number, over: Partial<ReportJobFile> = {}): ReportJobFile => ({
    n, kind: 'report', filename: `f${n}.pdf`, size: 10, media_type: 'application/pdf', sha256: null, label: null,
    report_format: 'pdf', item: n, warning: null, marking_warnings: 0, saved_report_id: null,
    saved_evidence_id: null, save_error: null, download_url: `/reports/jobs/j/files/${n}`, ...over,
});

const job = (over: Partial<ReportJob> = {}): ReportJob => ({
    id: 'j', state: 'queued', engagement_id: 'e', engagement_name: 'Op', created_at: '2026-12-22T10:00:00Z',
    started_at: null, finished_at: null, expires_at: null, queue_position: 1, progress: null, error: null,
    cancel_requested: false, zip: false, save_to_engagement: false, items: [], files: [], ...over,
});

describe('polling', () => {
    it('polls every 2 s while a job is unfinished, else not at all', () => {
        expect(jobsPollInterval(undefined)).toBe(false);
        expect(jobsPollInterval([])).toBe(false);
        expect(jobsPollInterval([job({ state: 'done' }), job({ state: 'failed' })])).toBe(false);
        expect(jobsPollInterval([job({ state: 'done' }), job({ state: 'queued' })])).toBe(2000);
        expect(jobsPollInterval([job({ state: 'running' })])).toBe(2000);
    });
});

describe('jobStatusText', () => {
    it('says where the job is', () => {
        expect(jobStatusText(job({ queue_position: 1 }))).toBe('Queued: next');
        expect(jobStatusText(job({ queue_position: 2 }))).toBe('Queued: 1 job ahead');
        expect(jobStatusText(job({ queue_position: 4 }))).toBe('Queued: 3 jobs ahead');
        expect(jobStatusText(job({ state: 'running', progress: 'Building 2 of 3: Executive brief (PDF)' })))
            .toBe('Building 2 of 3: Executive brief (PDF)');
        expect(jobStatusText(job({ state: 'running', cancel_requested: true }))).toBe('Stopping after the current file…');
        expect(jobStatusText(job({ state: 'done', files: [file(0)] }))).toBe('Ready');
        expect(jobStatusText(job({
            state: 'done', files: [file(0), file(1), file(2, { kind: 'zip' })],
            items: [{ label: 'a', layout_id: 'l', layout_name: 'l', report_format: 'pdf', state: 'done', error: null },
                { label: 'b', layout_id: 'l', layout_name: 'l', report_format: 'pdf', state: 'done', error: null },
                { label: 'c', layout_id: 'l', layout_name: 'l', report_format: 'xlsx', state: 'failed', error: 'x' }],
        }))).toBe('2 files ready (1 failed)');
        expect(jobStatusText(job({ state: 'failed', error: 'Too large' }))).toBe('Too large');
        expect(jobStatusText(job({ state: 'cancelled' }))).toBe('Cancelled');
    });
});

describe('newlyFinished', () => {
    it('announces only jobs seen unfinished before', () => {
        const before = new Map<string, ReportJobState>([['a', 'running'], ['b', 'queued'], ['c', 'done']]);
        const after = [job({ id: 'a', state: 'done' }), job({ id: 'b', state: 'running' }),
            job({ id: 'c', state: 'done' }), job({ id: 'd', state: 'failed' })];
        expect(newlyFinished(before, after).map(j => j.id)).toEqual(['a']);
        expect(newlyFinished(new Map([['b', 'queued']]), [job({ id: 'b', state: 'failed' })]).map(j => j.id)).toEqual(['b']);
    });
});

describe('primaryFile', () => {
    it('offers the zip, else the first file', () => {
        expect(primaryFile(job())).toBeNull();
        expect(primaryFile(job({ files: [file(0)] }))?.n).toBe(0);
        expect(primaryFile(job({ files: [file(0), file(1), file(2, { kind: 'zip' })] }))?.kind).toBe('zip');
    });
});

describe('several files', () => {
    const layouts = [{ id: 'full', name: 'Standard report' }, { id: 'brief', name: 'Executive brief' },
        { id: 'brief2', name: 'Executive brief (2)' }];
    const names = { 'executive-brief': 'Executive brief', 'attestation-letter': 'Attestation letter' };

    it('finds the layout made from a starting layout by its name', () => {
        expect(layoutForTemplate(layouts, 'Executive brief')).toBe('brief');
        expect(layoutForTemplate(layouts.slice(2), 'executive brief')).toBe('brief2');
        expect(layoutForTemplate(layouts, 'Attestation letter')).toBeNull();
        expect(layoutForTemplate(layouts, undefined)).toBeNull();
    });

    it('builds the bundle, leaving out what has no layout', () => {
        const extras = effectiveExtras({ ...DEFAULT_BUNDLE_CHOICES, letter: { on: true } }, layouts, names, 'full');
        expect(extras).toEqual({
            brief: { on: true, layoutId: 'brief' }, spreadsheet: { on: true, layoutId: 'full' },
            letter: { on: true, layoutId: null },
        });
        const { items, skipped } = buildBundle({ layoutId: 'full', format: 'docx', extras });
        expect(items).toEqual([
            { layout_id: 'full', report_format: 'docx', label: 'Full report' },
            { layout_id: 'brief', report_format: 'pdf', label: 'Executive brief' },
            { layout_id: 'full', report_format: 'xlsx', label: 'Findings spreadsheet' },
        ]);
        expect(skipped).toEqual(['Attestation letter']);
    });

    it('keeps a picked layout while it exists', () => {
        const picked = { ...DEFAULT_BUNDLE_CHOICES, brief: { on: true, layoutId: 'brief2' } };
        expect(effectiveExtras(picked, layouts, names, 'full').brief.layoutId).toBe('brief2');
        const gone = { ...DEFAULT_BUNDLE_CHOICES, brief: { on: true, layoutId: 'deleted' } };
        expect(effectiveExtras(gone, layouts, names, 'full').brief.layoutId).toBe('brief');
    });

    it('jobs build the report formats; the JSON exports stay synchronous', () => {
        expect(['pdf', 'docx', 'html', 'markdown', 'xlsx'].every(f => isJobFormat(f as never))).toBe(true);
        expect(isJobFormat('json_zip')).toBe(false);
        expect(isJobFormat('json_layout_zip')).toBe(false);
    });
});
