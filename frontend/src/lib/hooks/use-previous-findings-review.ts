/**
 * "Review previous findings" on an engagement (docs/finding-history.md):
 * the walk-through over the findings of the client's earlier engagements
 * that were not closed there, and what this engagement recorded about each
 * (a link, or a Fixed / Not tested verification). routers/finding_history.py.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { FindingLinkRelation, PreviousFindingRef } from './use-finding-links';

export type ReviewOutcome = 'STILL_OPEN' | 'REFOUND' | 'PARTIALLY_FIXED' | 'FIXED' | 'NOT_TESTED';

export interface FindingVerification {
    id: string;
    engagement_id: string;
    outcome: 'FIXED' | 'NOT_TESTED';
    outcome_label: string;
    note: string | null;
    marked_fixed: boolean;
    previous: PreviousFindingRef;
    created_at: string;
    created_by: string | null;
}

export interface ReviewItem {
    previous: PreviousFindingRef;
    state: 'unreviewed' | 'linked' | 'verified';
    links: { link_id: string; finding_id: string; title: string; relation: FindingLinkRelation; relation_label: string }[];
    verification: FindingVerification | null;
}

export interface ReviewList {
    items: ReviewItem[];
    total: number;
    reviewed: number;
    unreviewed: number;
    hidden_engagements: number;
    has_client: boolean;
    can_edit: boolean;
    can_create: boolean;
}

/** The server caps a page at 200 (list_params(max_limit=200)). */
export const REVIEW_PAGE_MAX = 200;
const KEY = 'previous-findings-review';

export function usePreviousFindingsReview(engagementId: string | undefined, opts: { limit?: number; enabled?: boolean } = {}) {
    const limit = Math.min(opts.limit ?? REVIEW_PAGE_MAX, REVIEW_PAGE_MAX);
    return useQuery({
        queryKey: [KEY, engagementId, limit],
        queryFn: async () => (await api.get<ReviewList>(`/finding-history/engagements/${engagementId}/review`, {
            params: { limit } })).data,
        enabled: !!engagementId && (opts.enabled ?? true),
        staleTime: 30_000,
    });
}

export interface ReviewRecord {
    previous_finding_id: string;
    outcome: ReviewOutcome;
    finding_id?: string | null;
    create_finding?: boolean;
    note?: string | null;
    mark_previous_fixed?: boolean;
}

export function useRecordReview(engagementId: string) {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (payload: ReviewRecord) => (await api.post<{ item: ReviewItem; created_finding_id: string | null }>(
            `/finding-history/engagements/${engagementId}/review`, payload)).data,
        onSuccess: (data) => {
            qc.invalidateQueries({ queryKey: [KEY] });
            qc.invalidateQueries({ queryKey: ['finding-links'] });
            if (data.created_finding_id) qc.invalidateQueries({ queryKey: ['findings'] });
        },
    });
}

export function useDeleteVerification() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/finding-history/verifications/${id}`); },
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}
