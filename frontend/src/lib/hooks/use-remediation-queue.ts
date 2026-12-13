import { useQuery } from '@tanstack/react-query';
import api from '../api';

/** One engagement row of GET /remediation/queue (backend schemas/work_queue.py). */
export interface RemediationQueueRow {
    engagement_id: string;
    engagement_name: string;
    client_name: string | null;
    status: string;
    /** Wall-clock (no zone): parse with parseDateOnly. */
    start_date: string | null;
    end_date: string | null;
    total_findings: number;
    /** Non-excluded findings: the remediation denominator. */
    counted_findings: number;
    fixed_findings: number;
    open_findings: number;
    /** fixed ÷ counted (client-analytics definition); null with nothing counted. */
    remediation_pct: number | null;
    open_critical: number;
    open_high: number;
    /** Outstanding cleanup artifacts; null without cleanup_view on the engagement. */
    pending_cleanup: number | null;
    oldest_open_days: number | null;
    oldest_open_created_at: string | null;
}

export interface RemediationQueue {
    items: RemediationQueueRow[];
}

/** Remediation progress of every engagement the caller can view that has
 *  findings (the Remediation page before an engagement is picked). */
export function useRemediationQueue(enabled = true) {
    return useQuery({
        queryKey: ['remediation-queue'],
        queryFn: async () => (await api.get<RemediationQueue>('/remediation/queue')).data,
        enabled,
        staleTime: 30_000,
    });
}
