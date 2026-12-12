import { useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';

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

            // Extract filename from Content-Disposition header
            const contentDisposition = String(response.headers['content-disposition'] ?? '');
            let filename = 'report.pdf';
            if (contentDisposition) {
                const filenameMatch = contentDisposition.match(/filename="?([^"]+)"?/i);
                if (filenameMatch && filenameMatch.length === 2) filename = filenameMatch[1];
            }

            // Determine mime type
            const mimeType = String(response.headers['content-type'] ?? 'application/octet-stream');

            const warnHeader = response.headers['x-marking-warnings'];
            const markingWarnings = warnHeader ? parseInt(String(warnHeader), 10) || 0 : 0;

            return {
                blob: new Blob([response.data]),
                filename,
                mimeType,
                markingWarnings,
            };
        },
    });
}


/**
 * Save a generated report as an engagement attachment.
 */
export function useSaveReportToEngagement() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({
            blob,
            filename,
            engagementId,
        }: {
            blob: Blob;
            filename: string;
            engagementId: string;
        }) => {
            const formData = new FormData();
            formData.append('file', blob, filename);
            formData.append('engagement_id', engagementId);
            formData.append('filename', filename);

            const { data } = await api.post<{
                id: string;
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
        },
    });
}
