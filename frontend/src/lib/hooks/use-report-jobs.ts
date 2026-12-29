import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { downloadBlob } from '../download';
import { jobsPollInterval, type ReportJob, type ReportJobBundleItem, type ReportJobFile } from '../report-jobs';
import type { ReportConfiguration } from './use-reports';

export type { ReportJob, ReportJobFile, ReportJobBundleItem, ReportJobState, ReportJobItemStatus } from '../report-jobs';

/** POST /reports/jobs: the generate request, plus several files (`bundle`),
 *  a zip of them, and saving each to the engagement. */
export interface ReportJobRequest extends ReportConfiguration {
    bundle?: ReportJobBundleItem[];
    zip?: boolean;
    save_to_engagement?: boolean;
    /** With save_to_engagement: pin the first saved file as the current report. */
    pin?: boolean;
}

export const REPORT_JOBS_KEY = ['report-jobs'] as const;

/**
 * Your report jobs (unfinished, and finished until their files expire).
 * Polled every 2 s while one is unfinished; the server's `report_job_updated`
 * nudge on the user channel refreshes it at once (dashboard layout).
 */
export function useReportJobs(enabled = true) {
    return useQuery({
        queryKey: REPORT_JOBS_KEY,
        queryFn: async () => (await api.get<ReportJob[]>('/reports/jobs')).data,
        enabled,
        staleTime: 30_000,
        refetchInterval: (query) => jobsPollInterval(query.state.data),
        // Keep polling a running job while the tab is in the background: the
        // point is that the user works elsewhere.
        refetchIntervalInBackground: true,
        retry: false,
    });
}

export function useCreateReportJob() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (body: ReportJobRequest) => (await api.post<ReportJob>('/reports/jobs', body)).data,
        onSuccess: (job) => {
            queryClient.setQueryData<ReportJob[]>(REPORT_JOBS_KEY, (old) => [job, ...(old ?? []).filter(j => j.id !== job.id)]);
            queryClient.invalidateQueries({ queryKey: REPORT_JOBS_KEY });
        },
    });
}

/** Cancel an unfinished job, or delete a finished one and its files. */
export function useDeleteReportJob() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (jobId: string) => { await api.delete(`/reports/jobs/${jobId}`); },
        onSuccess: (_d, jobId, _c) => {
            queryClient.setQueryData<ReportJob[]>(REPORT_JOBS_KEY, (old) => old?.map(j =>
                j.id === jobId && j.state === 'queued' ? { ...j, state: 'cancelled' as const } : j));
            queryClient.invalidateQueries({ queryKey: REPORT_JOBS_KEY });
        },
    });
}

/**
 * Save a finished job's file to the engagement: an Evidence file plus its
 * report record (Reporting tab's current / previous reports). Only names the
 * file: the server saves the copy it built, with the settings it used.
 */
export function useSaveReportJobFile() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ jobId, fileId, pin }: { jobId: string; fileId: number; engagementId: string; pin?: boolean }) =>
            (await api.post<{ id: string; report_id: string | null; filename: string; file_size: number; message: string }>(
                `/reports/jobs/${jobId}/files/${fileId}/save`, { pin: !!pin })).data,
        onSuccess: (_data, { engagementId }) => {
            queryClient.invalidateQueries({ queryKey: ['evidence', 'engagement', engagementId] });
            queryClient.invalidateQueries({ queryKey: ['engagements', engagementId, 'counts'] });
            queryClient.invalidateQueries({ queryKey: ['engagement-reports', engagementId] });
            queryClient.invalidateQueries({ queryKey: REPORT_JOBS_KEY });
        },
    });
}

/** A finished job's file as a Blob (for the preview, or to save). */
export async function fetchReportJobFile(file: ReportJobFile): Promise<Blob> {
    const res = await api.get(file.download_url, { responseType: 'blob' });
    return new Blob([res.data], { type: file.media_type });
}

export async function downloadReportJobFile(file: ReportJobFile): Promise<void> {
    downloadBlob(await fetchReportJobFile(file), file.filename);
}
