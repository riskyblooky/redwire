'use client';

/**
 * App-wide: announces a report job that finished while you were elsewhere in
 * the app (a toast with Download, or View for several files). Mounted once in
 * the dashboard layout. Jobs the Reporting tab is showing itself are skipped
 * (it opens the preview instead).
 */
import { useEffect, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { downloadReportJobFile, useReportJobs } from '@/lib/hooks/use-report-jobs';
import { isActive, isForeground, newlyFinished, primaryFile, type ReportJobState } from '@/lib/report-jobs';
import { getErrorMessage } from '@/components/ui/confirm-dialog';

// The jobs last seen unfinished, kept for the browser tab's session: a job
// that finishes while a page reloads (a full navigation) is still announced.
const SEEN_KEY = 'rw-report-jobs-unfinished';

function storedUnfinished(): Map<string, ReportJobState> | null {
    try {
        const ids: unknown = JSON.parse(sessionStorage.getItem(SEEN_KEY) ?? 'null');
        return Array.isArray(ids) ? new Map(ids.map(id => [String(id), 'running' as const])) : null;
    } catch {
        return null;
    }
}

export function ReportJobsWatcher({ enabled }: { enabled: boolean }) {
    const router = useRouter();
    const { data: jobs } = useReportJobs(enabled);
    const seen = useRef<Map<string, ReportJobState> | null>(null);

    useEffect(() => {
        if (!jobs) return;
        // First load: only jobs this tab saw unfinished are news.
        const before = seen.current ?? storedUnfinished();
        seen.current = new Map(jobs.map(j => [j.id, j.state]));
        try {
            sessionStorage.setItem(SEEN_KEY, JSON.stringify(jobs.filter(isActive).map(j => j.id)));
        } catch { /* private mode: announce only within this page */ }
        if (!before) return;
        for (const job of newlyFinished(before, jobs)) {
            if (isForeground(job.id)) continue;
            const where = job.engagement_name ? ` for ${job.engagement_name}` : '';
            const reportingTab = `/engagements/${job.engagement_id}?tab=reporting`;
            if (job.state === 'done') {
                const file = primaryFile(job);
                const many = job.files.filter(f => f.kind === 'report').length > 1;
                toast.success(many ? `Your reports${where} are ready` : `Your report${where} is ready`, {
                    description: file?.filename,
                    duration: 10_000,
                    action: file ? {
                        label: 'Download',
                        onClick: () => { downloadReportJobFile(file).catch(e => toast.error(getErrorMessage(e, 'Download failed'))); },
                    } : { label: 'View', onClick: () => router.push(reportingTab) },
                });
            } else if (job.state === 'failed') {
                toast.error(`Report job${where} failed`, {
                    description: job.error ?? undefined,
                    action: { label: 'View', onClick: () => router.push(reportingTab) },
                });
            }
        }
    }, [jobs, router]);

    return null;
}
