// The render job panel and the "several files" picker rendered to static
// markup (no DOM: vitest runs in node): what each job state shows.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { ReportJob, ReportJobFile } from '@/lib/report-jobs';
import { DEFAULT_BUNDLE_CHOICES } from '@/lib/report-jobs';
import { ReportBundlePicker, ReportJobPanel } from '../report-job-panel';

const noop = () => {};

const file = (n: number, over: Partial<ReportJobFile> = {}): ReportJobFile => ({
    n, kind: 'report', filename: `Acme_RT-1_v1.0_Op${n ? `_${n}` : ''}.pdf`, size: 2048, media_type: 'application/pdf',
    sha256: 'ab', label: 'Full report', report_format: 'pdf', item: n, warning: null, marking_warnings: 0,
    saved_report_id: null, saved_evidence_id: null, save_error: null, download_url: `/reports/jobs/j/files/${n}`, ...over,
});

const item = (label: string, state: 'pending' | 'running' | 'done' | 'failed', error: string | null = null) =>
    ({ label, layout_id: 'l', layout_name: label, report_format: 'pdf' as const, state, error });

const job = (over: Partial<ReportJob> = {}): ReportJob => ({
    id: 'j', state: 'queued', engagement_id: 'e', engagement_name: 'Op', created_at: '2026-12-22T10:00:00Z',
    started_at: null, finished_at: null, expires_at: null, queue_position: 2, progress: null, error: null,
    cancel_requested: false, zip: false, save_to_engagement: false, items: [item('Main', 'pending')], files: [], ...over,
});

const panel = (j: ReportJob, preview = false) => renderToStaticMarkup(createElement(ReportJobPanel, {
    job: j, onCancel: noop, onClear: noop, onDownload: noop, onPreview: preview ? noop : undefined,
}));

describe('ReportJobPanel', () => {
    it('queued: its place, Cancel, no files', () => {
        const html = panel(job());
        expect(html).toContain('data-state="queued"');
        expect(html).toContain('Queued: 1 job ahead');
        expect(html).toContain('keep working anywhere in the app');
        expect(html).toContain('Cancel');
        expect(html).not.toContain('Download');
    });

    it('running: the progress line', () => {
        const html = panel(job({ state: 'running', queue_position: 1, progress: 'Building Main (PDF)', items: [item('Main', 'running')] }));
        expect(html).toContain('data-state="running"');
        expect(html).toContain('Building Main (PDF)');
        expect(html).toContain('Cancel');
    });

    it('done, one file: Download and Preview, Clear', () => {
        const html = panel(job({ state: 'done', queue_position: null, expires_at: '2026-12-22T11:00:00Z',
            items: [item('Main', 'done')], files: [file(0, { warning: 'Placeholder text is still in 1 section' })] }), true);
        expect(html).toContain('Ready');
        expect(html).toContain('Acme_RT-1_v1.0_Op.pdf');
        expect(html).toContain('aria-label="Download Acme_RT-1_v1.0_Op.pdf"');
        expect(html).toContain('Preview');
        expect(html).toContain('Clear');
        expect(html).not.toContain('>Cancel');
        expect(html).toContain('Placeholder text is still in 1 section');
        expect(html).toContain('Files are kept until');
    });

    it('done, a bundle: one row per item, the failed one with its error, saved badges, the zip', () => {
        const html = panel(job({
            state: 'done', queue_position: null, save_to_engagement: true,
            items: [item('Full report', 'done'), item('Executive brief', 'done'), item('Attestation letter', 'failed', 'Template broken')],
            files: [file(0, { saved_report_id: 'r1' }), file(1, { label: 'Executive brief', saved_report_id: 'r2' }),
                file(2, { kind: 'zip', filename: 'Acme_Reports.zip', item: null })],
        }));
        expect(html).toContain('2 files ready (1 failed)');
        expect(html.match(/data-item-state="done"/g)).toHaveLength(2);
        expect(html).toContain('data-item-state="failed"');
        expect(html).toContain('Template broken');
        expect(html.match(/> ?Saved<\//g)).toHaveLength(2);
        expect(html).toContain('Acme_Reports.zip');
        expect(html).not.toContain('Preview');      // no preview for a bundle
    });

    it('failed: the message', () => {
        const html = panel(job({ state: 'failed', queue_position: null, error: 'This report is too large to build as one PDF' }));
        expect(html).toContain('data-state="failed"');
        expect(html).toContain('This report is too large to build as one PDF');
    });
});

describe('ReportBundlePicker', () => {
    const render = (effective: Parameters<typeof ReportBundlePicker>[0]['effective'], over = {}) =>
        renderToStaticMarkup(createElement(ReportBundlePicker, {
            format: 'pdf', layouts: [{ id: 'full', name: 'Standard' }, { id: 'b', name: 'Executive brief' }],
            choices: { ...DEFAULT_BUNDLE_CHOICES, letter: { on: true } }, effective, onChange: noop, onCreate: noop,
            creating: null, zip: true, onZip: noop, save: true, onSave: noop, pin: false, onPin: noop, canSave: true,
            missing: [{ key: 'letter', templateId: 't-letter' }], ...over,
        }));

    it('offers to create a missing layout from its starting layout', () => {
        const html = render({ brief: { on: true, layoutId: 'b' }, spreadsheet: { on: true, layoutId: 'full' },
            letter: { on: true, layoutId: null } });
        expect(html).toContain('Full report');
        expect(html).toContain('aria-label="Executive brief layout"');
        expect(html).toContain('No attestation letter layout in this engagement.');
        expect(html).toContain('Create from the starting layout');
        expect(html).toContain('Save each file to the engagement');
        expect(html).toContain('Pin the full report as current');
    });

    it('no saving without evidence_create; a missing layout with no template is skipped', () => {
        const html = render({ brief: { on: true, layoutId: 'b' }, spreadsheet: { on: true, layoutId: 'full' },
            letter: { on: true, layoutId: null } }, { canSave: false, missing: [{ key: 'letter', templateId: null }] });
        expect(html).not.toContain('Save each file');
        expect(html).toContain('It will be skipped.');
    });
});
