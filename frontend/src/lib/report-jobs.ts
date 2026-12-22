/**
 * Render jobs (POST /reports/jobs): reports built in the background, one
 * file or several from one request. The pure part: state words, polling,
 * what finished since the last look, and the "several files" preset. The
 * TanStack Query hooks are in hooks/use-report-jobs.ts.
 */
import type { ReportFormat } from './hooks/use-reports';

export type ReportJobState = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';

export interface ReportJobItemStatus {
    label: string;
    layout_id: string;
    layout_name: string;
    report_format: ReportFormat;
    state: 'pending' | 'running' | 'done' | 'failed';
    error: string | null;
}

export interface ReportJobFile {
    n: number;
    /** report: a built file; zip: every file of the job in one zip. */
    kind: 'report' | 'zip';
    filename: string;
    size: number;
    media_type: string;
    sha256: string | null;
    label: string | null;
    report_format: ReportFormat | null;
    item: number | null;
    warning: string | null;
    marking_warnings: number;
    saved_report_id: string | null;
    saved_evidence_id: string | null;
    save_error: string | null;
    /** Relative to the API (`/reports/jobs/{id}/files/{file_id}`). */
    download_url: string;
}

export interface ReportJob {
    id: string;
    state: ReportJobState;
    engagement_id: string;
    engagement_name: string | null;
    created_at: string;
    started_at: string | null;
    finished_at: string | null;
    expires_at: string | null;
    /** While queued or running: 1 = its turn (or running), 2 = one job ahead... */
    queue_position: number | null;
    progress: string | null;
    error: string | null;
    cancel_requested: boolean;
    zip: boolean;
    save_to_engagement: boolean;
    items: ReportJobItemStatus[];
    files: ReportJobFile[];
}

/** One file of a bundle: omitted fields take the request's own. */
export interface ReportJobBundleItem {
    layout_id?: string;
    report_format?: ReportFormat;
    docx_template_id?: string;
    pdf_engine?: 'weasyprint' | 'reportlab';
    label?: string;
}

/** The formats a job builds (the JSON exports stay synchronous). */
export const JOB_FORMATS: readonly ReportFormat[] = ['pdf', 'docx', 'html', 'markdown', 'xlsx'];

export const isJobFormat = (f: ReportFormat) => JOB_FORMATS.includes(f);

export const isActive = (job: Pick<ReportJob, 'state'>) => job.state === 'queued' || job.state === 'running';

/** How often to poll the job list: every 2 s while a job is unfinished, else not
 *  at all (a WebSocket nudge on the user channel refreshes it anyway). */
export function jobsPollInterval(jobs: readonly Pick<ReportJob, 'state'>[] | undefined): number | false {
    return jobs?.some(isActive) ? 2_000 : false;
}

const FORMAT_WORD: Record<string, string> = {
    pdf: 'PDF', docx: 'Word', html: 'HTML', markdown: 'Markdown', xlsx: 'Spreadsheet',
};

export const formatWord = (f: string | null | undefined) => (f ? FORMAT_WORD[f] ?? f : '');

/** One line on where the job is. */
export function jobStatusText(job: ReportJob): string {
    switch (job.state) {
        case 'queued': {
            const ahead = Math.max(0, (job.queue_position ?? 1) - 1);
            return ahead === 0 ? 'Queued: next' : `Queued: ${ahead} ${ahead === 1 ? 'job' : 'jobs'} ahead`;
        }
        case 'running':
            if (job.cancel_requested) return 'Stopping after the current file…';
            return job.progress || 'Building…';
        case 'done': {
            const n = job.files.filter(f => f.kind === 'report').length;
            const failed = job.items.filter(i => i.state === 'failed').length;
            return (n === 1 ? 'Ready' : `${n} files ready`) + (failed ? ` (${failed} failed)` : '');
        }
        case 'failed':
            return job.error || 'Failed';
        case 'cancelled':
            return 'Cancelled';
    }
}

/** Jobs that were unfinished in `before` and are finished in `after`: the
 *  ones to announce. A job first seen already finished is not announced
 *  (it finished before this page loaded). */
export function newlyFinished(before: ReadonlyMap<string, ReportJobState>, after: readonly ReportJob[]): ReportJob[] {
    return after.filter(j => !isActive(j) && (before.get(j.id) === 'queued' || before.get(j.id) === 'running'));
}

/** The file to offer from a toast: the zip when there is one, else the only file. */
export function primaryFile(job: ReportJob): ReportJobFile | null {
    const zip = job.files.find(f => f.kind === 'zip');
    if (zip) return zip;
    const reports = job.files.filter(f => f.kind === 'report');
    return reports.length === 1 ? reports[0] : reports[0] ?? null;
}

/** Jobs the Reporting tab shows itself (it opens the preview), so the
 *  app-wide watcher doesn't toast them too. */
const foreground = new Set<string>();
export const showInForeground = (id: string) => { foreground.add(id); };
export const releaseForeground = (id: string) => { foreground.delete(id); };
export const isForeground = (id: string) => foreground.has(id);

// ── "Several files" ─────────────────────────────────────────────────────────

/** The preset's extra files beside the full report. `slug` is the system
 *  starting layout (template) to create one from when the engagement has none. */
export const BUNDLE_EXTRAS = [
    { key: 'brief', label: 'Executive brief', slug: 'executive-brief', format: 'pdf' },
    { key: 'spreadsheet', label: 'Findings spreadsheet', slug: null, format: 'xlsx' },
    { key: 'letter', label: 'Attestation letter', slug: 'attestation-letter', format: 'pdf' },
] as const satisfies readonly { key: string; label: string; slug: string | null; format: ReportFormat }[];

export type BundleExtraKey = typeof BUNDLE_EXTRAS[number]['key'];

/** The engagement's layout for a starting layout: one named as the template
 *  is (a layout made from it keeps its name), else none. */
export function layoutForTemplate(layouts: readonly { id: string; name: string }[], templateName: string | undefined): string | null {
    if (!templateName) return null;
    const want = templateName.trim().toLowerCase();
    return layouts.find(l => l.name.trim().toLowerCase() === want)?.id
        ?? layouts.find(l => l.name.trim().toLowerCase().startsWith(want))?.id
        ?? null;
}

/** The bundle a "several files" request sends: the full report from the open
 *  layout in the chosen format, then each ticked extra with its layout (the
 *  spreadsheet from the open layout). Extras with no layout are left out and
 *  named in `skipped`. */
export function buildBundle({ layoutId, format, extras }: {
    layoutId: string;
    format: ReportFormat;
    extras: Partial<Record<BundleExtraKey, { on: boolean; layoutId: string | null }>>;
}): { items: ReportJobBundleItem[]; skipped: string[] } {
    const items: ReportJobBundleItem[] = [{ layout_id: layoutId, report_format: format, label: 'Full report' }];
    const skipped: string[] = [];
    for (const extra of BUNDLE_EXTRAS) {
        const pick = extras[extra.key];
        if (!pick?.on) continue;
        const layout = extra.slug ? pick.layoutId : (pick.layoutId ?? layoutId);
        if (!layout) {
            skipped.push(extra.label);
            continue;
        }
        items.push({ layout_id: layout, report_format: extra.format, label: extra.label });
    }
    return { items, skipped };
}

/** The choices in the "several files" picker: per extra, ticked or not and
 *  the layout picked (undefined = the automatic one). */
export type BundleChoices = Record<BundleExtraKey, { on: boolean; layoutId?: string | null }>;

export const DEFAULT_BUNDLE_CHOICES: BundleChoices = {
    brief: { on: true }, spreadsheet: { on: true }, letter: { on: false },
};

/** Each extra's layout: the one picked, else (brief, letter) the engagement's
 *  layout named as its starting layout, else (spreadsheet) the open layout. */
export function effectiveExtras(choices: BundleChoices, layouts: readonly { id: string; name: string }[],
    templateNames: Partial<Record<string, string>>, openLayoutId: string | null) {
    const out = {} as Record<BundleExtraKey, { on: boolean; layoutId: string | null }>;
    for (const extra of BUNDLE_EXTRAS) {
        const c = choices[extra.key];
        const picked = c.layoutId && layouts.some(l => l.id === c.layoutId) ? c.layoutId : null;
        const auto = extra.slug ? layoutForTemplate(layouts, templateNames[extra.slug]) : openLayoutId;
        out[extra.key] = { on: c.on, layoutId: picked ?? auto };
    }
    return out;
}
