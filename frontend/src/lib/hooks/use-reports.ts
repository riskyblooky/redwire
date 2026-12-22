import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { filenameFromDisposition } from '../download';
import { useLiveInvalidate } from './use-collaboration';

/** xlsx: the findings spreadsheet (one row per included finding). */
export type ReportFormat = 'pdf' | 'markdown' | 'html' | 'docx' | 'xlsx' | 'json_zip' | 'json_layout_zip';

export interface ReportConfiguration {
    engagement_id: string;
    layout_id: string;
    report_format: ReportFormat;
    exclude_severities: string[];
    theme_id?: string;
    marking_profile_id?: string;
    include_evidence?: boolean;
    finding_ids?: string[];
    testcase_ids?: string[];
    cleanup_ids?: string[];
    /** Word template for docx; omitted → the default template, else the starter. */
    docx_template_id?: string;
    /** The report's reference and version (cover, title block, file name).
     *  Omitted → the theme's (deprecated there). */
    reference?: string;
    version?: string;
    /** A draft copy: DRAFT watermark on PDF pages, a draft banner in HTML and
     *  Word. The server defaults to true; turn it off for the issued version. */
    draft?: boolean;
    /** PDF only: password needed to open the file (printable ASCII, up to 32
     *  characters). Write-only: never sent as part of a saved report's settings. */
    pdf_password?: string;
    /** Recorded on a saved report's settings instead of the password. */
    password_protected?: boolean;
    /** PDF only, while both engines exist: `reportlab` is the Classic engine,
     *  a per-generation fallback. Omitted → the site default (the new engine
     *  unless an administrator switched back). The server's PDF_ENGINE_FORCE wins. */
    pdf_engine?: PdfEngine;
    /** Set by the server on a saved report: the engine the request asked for
     *  (null = the site default). `pdf_engine` there is the engine used. */
    pdf_engine_requested?: PdfEngine | null;
}

/** The PDF engines while both exist: `weasyprint` (new), `reportlab` (Classic). */
export type PdfEngine = 'weasyprint' | 'reportlab';

/** A generate request as it is recorded with the saved report: the PDF
 *  password replaced by `password_protected`. */
export function settingsForSave(config: ReportConfiguration): ReportConfiguration {
    const { pdf_password, ...rest } = config;
    return pdf_password ? { ...rest, password_protected: true } : rest;
}

export interface GenerateReportResult {
    blob: Blob;
    filename: string;
    mimeType: string;
    markingWarnings?: number;
    /** Something about the report the reader should know (e.g. a Word template that prints no markings). */
    reportWarning?: string;
    /** PDF only: the engine that built it (X-Report-Engine). */
    engine?: PdfEngine;
}

/**
 * Generate a report and return the blob + filename for preview.
 * Does NOT auto-download — the caller decides what to do with the result.
 */
export function useGenerateReport() {
    return useMutation({
        mutationFn: async (config: ReportConfiguration): Promise<GenerateReportResult> => {
            const response = await api.post('/reports/generate', config, {
                responseType: 'blob',
            });

            // The server's filename (its UTF-8 form when the name isn't ASCII).
            const filename = filenameFromDisposition(String(response.headers['content-disposition'] ?? ''), 'report.pdf');

            // Determine mime type
            const mimeType = String(response.headers['content-type'] ?? 'application/octet-stream');

            const warnHeader = response.headers['x-marking-warnings'];
            const markingWarnings = warnHeader ? parseInt(String(warnHeader), 10) || 0 : 0;
            const reportWarning = response.headers['x-report-warning'] ? String(response.headers['x-report-warning']) : undefined;
            const engineHeader = String(response.headers['x-report-engine'] ?? '');
            const engine = engineHeader === 'weasyprint' || engineHeader === 'reportlab' ? engineHeader : undefined;

            return {
                blob: new Blob([response.data]),
                filename,
                mimeType,
                markingWarnings,
                reportWarning,
                engine,
            };
        },
    });
}


/**
 * Save a generated report to the engagement: an Evidence file plus its
 * report record (Reporting tab's current / previous reports).
 */
export function useSaveReportToEngagement() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({
            blob,
            filename,
            engagementId,
            settings,
            label,
            pin,
        }: {
            blob: Blob;
            filename: string;
            engagementId: string;
            /** The generate request it was made with: recorded on the report for "regenerate". */
            settings?: ReportConfiguration;
            label?: string;
            pin?: boolean;
        }) => {
            const formData = new FormData();
            formData.append('file', blob, filename);
            formData.append('engagement_id', engagementId);
            formData.append('filename', filename);
            if (settings) formData.append('settings', JSON.stringify(settingsForSave(settings)));
            if (label) formData.append('label', label);
            if (pin) formData.append('pin', 'true');

            const { data } = await api.post<{
                id: string;
                report_id: string | null;
                filename: string;
                file_size: number;
                message: string;
            }>('/reports/save-to-engagement', formData, {
                headers: { 'Content-Type': 'multipart/form-data' },
            });
            return data;
        },
        onSuccess: (_data, variables) => {
            // Invalidate attachments / evidence queries so the saved report shows up
            queryClient.invalidateQueries({ queryKey: ['evidence', 'engagement', variables.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['engagements', variables.engagementId, 'counts'] });
            queryClient.invalidateQueries({ queryKey: ['engagement-reports', variables.engagementId] });
        },
    });
}


export interface PreflightStatusCount {
    status: string;
    /** The configured label, as the app shows it (Draft, Confirmed, ...). */
    label: string;
    count: number;
}

export interface PreflightWarning {
    /** block_unsupported: a block the chosen format leaves out (section_id names it).
     *  unknown_variable: a text block's {{ … }} that is no report variable or
     *  has no value (left as typed). excluded_reference: a mention of a
     *  finding or figure the report leaves out, or a ref to a left-out finding.
     *  no_baseline: a retest results block with no issued report to compare with. */
    kind: 'placeholder' | 'no_evidence' | 'missing_fields' | 'missing_image' | 'excluded_reference' | 'possible_secret' | 'too_large' | 'block_unsupported' | 'unknown_variable' | 'no_baseline' | string;
    message: string;
    finding_id?: string | null;
    section_id?: string | null;
    /** The evidence file it is about (missing image, secret in a caption). */
    evidence_id?: string | null;
    /** Which field ("Description", "Evidence caption", ...). */
    field?: string | null;
}

/** What a report generated now would hold, and cheap checks on it (POST /reports/preflight). */
export interface ReportPreflight {
    has_findings_section: boolean;
    included: number;
    included_by_status: PreflightStatusCount[];
    excluded_by_status: PreflightStatusCount[];
    excluded_by_selection: number;
    excluded_by_layout: number;
    /** A layout with no findings block names no finding but counts every one
     *  picked (key facts, risk overview, counts variables): how many, by status. */
    counted?: number;
    counted_by_status?: PreflightStatusCount[];
    warnings: PreflightWarning[];
    /** The engagement has issued a report, so some finding numbers are permanent. */
    numbers_fixed?: boolean;
    /** Included findings with a permanent number. */
    numbers_permanent?: number;
    /** Included findings that get a new (provisional) number, numbers_new_first…numbers_new_last. */
    numbers_new?: number;
    numbers_new_first?: string | null;
    numbers_new_last?: string | null;
    /** The PDF engine used when the request names none (the server's forced
     *  engine, else the site default), and whether the server forces it. */
    pdf_engine_default?: PdfEngine;
    pdf_engine_forced?: boolean;
}

const PREFLIGHT_KEY = 'report-preflight';

/**
 * The Reporting tab's pre-flight check for a layout and finding selection
 * (the saved layout: reports are built from it). Refreshes live when a
 * finding, its evidence or a layout changes.
 */
export function useReportPreflight(engagementId: string, layoutId: string | null, findingIds?: string[], enabled = true,
    pdfEngine?: PdfEngine, reportFormat?: ReportFormat) {
    const on = !!engagementId && !!layoutId && enabled;
    const query = useQuery({
        queryKey: [PREFLIGHT_KEY, engagementId, layoutId, findingIds ?? null, pdfEngine ?? null, reportFormat ?? null],
        queryFn: async () => {
            const { data } = await api.post<ReportPreflight>('/reports/preflight', {
                engagement_id: engagementId,
                layout_id: layoutId,
                finding_ids: findingIds,
                pdf_engine: pdfEngine,
                // block_unsupported notes then name only what this format leaves out.
                report_format: reportFormat,
            });
            return data;
        },
        enabled: on,
        staleTime: 30_000,
    });
    useLiveInvalidate({ types: ['finding', 'evidence', 'report_layout'], keys: [[PREFLIGHT_KEY, engagementId]], enabled: on });
    return query;
}


// ── Mentions (docs/report-engine-weasyprint.md 7.3) ──

export interface MentionFinding {
    id: string;
    title: string;
    severity: string;
    /** The reference the report prints (frozen once issued); null when the
     *  layout leaves the finding out. */
    ref: string | null;
}

export interface MentionFigure {
    /** The evidence id. */
    id: string;
    finding_id: string;
    finding_ref: string;
    caption: string;
    filename: string;
}

export interface MentionTargets {
    findings: MentionFinding[];
    figures: MentionFigure[];
}

/** What a text block can mention: the engagement's findings with the number
 *  a report from this layout prints, and the evidence images it prints as
 *  figures (GET /reports/mention-targets). */
export function useMentionTargets(engagementId: string | null | undefined, layoutId?: string | null, enabled = true) {
    const on = !!engagementId && enabled;
    const query = useQuery({
        queryKey: ['report-mention-targets', engagementId, layoutId ?? null],
        queryFn: async () => (await api.get<MentionTargets>('/reports/mention-targets', {
            params: { engagement_id: engagementId, layout_id: layoutId || undefined },
        })).data,
        enabled: on,
        staleTime: 30_000,
    });
    useLiveInvalidate({ types: ['finding', 'evidence', 'report_layout'], keys: [['report-mention-targets', engagementId]], enabled: on });
    return query;
}
