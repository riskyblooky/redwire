import { useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { filenameFromDisposition } from '../download';

export type ReportFormat = 'pdf' | 'markdown' | 'html' | 'docx' | 'json_zip' | 'json_layout_zip';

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
}

export interface GenerateReportResult {
    blob: Blob;
    filename: string;
    mimeType: string;
    markingWarnings?: number;
    /** Something about the report the reader should know (e.g. a Word template that prints no markings). */
    reportWarning?: string;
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

            return {
                blob: new Blob([response.data]),
                filename,
                mimeType,
                markingWarnings,
                reportWarning,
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
            if (settings) formData.append('settings', JSON.stringify(settings));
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
