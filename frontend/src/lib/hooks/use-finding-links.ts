/**
 * Finding history across a client's engagements (docs/finding-history.md):
 * the links from a finding to the same finding in the client's earlier
 * engagements, and the ranked suggestions (routers/finding_history.py).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';

export type FindingLinkRelation = 'STILL_OPEN' | 'REFOUND' | 'PARTIALLY_FIXED' | 'RELATED';

/** The older finding. `visible: false`: the caller can't open its
 *  engagement, so nothing names it. */
export interface PreviousFindingRef {
    visible: boolean;
    finding_id: string | null;
    title: string | null;
    report_number: string | null;
    severity: string | null;
    status: string | null;
    status_label: string | null;
    engagement_id: string | null;
    engagement_name: string | null;
    engagement_start: string | null;
    /** The older finding is gone (deleted, or not on this server after an import). */
    snapshot_only: boolean;
}

export interface FindingLink {
    id: string;
    finding_id: string;
    relation: FindingLinkRelation;
    relation_label: string;
    note: string | null;
    previous: PreviousFindingRef;
    /** The line reports print under the finding. */
    report_line: string;
    created_at: string;
    created_by: string | null;
}

export interface FindingLinks {
    items: FindingLink[];
    total: number;
    has_client: boolean;
    can_edit: boolean;
}

export interface FindingSuggestion {
    previous_finding_id: string;
    title: string;
    severity: string;
    status: string;
    status_label: string;
    report_number: string | null;
    engagement_id: string;
    engagement_name: string;
    engagement_start: string | null;
    score: number;
    reasons: ('template' | 'title' | 'assets')[];
    suggested_relation: FindingLinkRelation;
}

const KEY = 'finding-links';

export function useFindingLinks(findingId: string | undefined) {
    return useQuery({
        queryKey: [KEY, findingId],
        queryFn: async () => (await api.get<FindingLinks>(`/finding-history/findings/${findingId}/links`)).data,
        enabled: !!findingId,
        staleTime: 30_000,
    });
}

export function useFindingSuggestions(findingId: string | undefined, enabled = true) {
    return useQuery({
        queryKey: [KEY, findingId, 'suggestions'],
        queryFn: async () => (await api.get<{ items: FindingSuggestion[] }>(
            `/finding-history/findings/${findingId}/suggestions`, { params: { limit: 6 } })).data.items,
        enabled: !!findingId && enabled,
        staleTime: 30_000,
    });
}

/** The create-finding hint: earlier findings that look like the one being written. */
export function useDraftFindingSuggestions(engagementId: string | undefined, draft: {
    title: string; templateId?: string | null; assetIds?: string[];
}) {
    const title = draft.title.trim();
    const assetIds = draft.assetIds ?? [];
    const ready = !!engagementId && (title.length >= 4 || !!draft.templateId || assetIds.length > 0);
    return useQuery({
        queryKey: [KEY, 'draft', engagementId, title, draft.templateId ?? null, assetIds],
        queryFn: async () => (await api.get<{ items: FindingSuggestion[] }>(
            `/finding-history/engagements/${engagementId}/suggestions`, {
                params: { title, template_id: draft.templateId || undefined, asset_ids: assetIds, limit: 3 },
                paramsSerializer: { indexes: null },
            })).data.items,
        enabled: ready,
        staleTime: 60_000,
        placeholderData: (prev) => prev,
    });
}

export interface FindingLinkCreate {
    finding_id: string;
    previous_finding_id: string;
    relation: FindingLinkRelation;
    note?: string | null;
}

function useInvalidateHistory() {
    const qc = useQueryClient();
    return () => {
        qc.invalidateQueries({ queryKey: [KEY] });
        qc.invalidateQueries({ queryKey: ['previous-findings-review'] });
    };
}

export function useCreateFindingLink() {
    const invalidate = useInvalidateHistory();
    return useMutation({
        mutationFn: async (payload: FindingLinkCreate) =>
            (await api.post<FindingLink>('/finding-history/links', payload)).data,
        onSuccess: invalidate,
    });
}

export function useUpdateFindingLink() {
    const invalidate = useInvalidateHistory();
    return useMutation({
        mutationFn: async ({ id, ...payload }: { id: string; relation?: FindingLinkRelation; note?: string | null }) =>
            (await api.put<FindingLink>(`/finding-history/links/${id}`, payload)).data,
        onSuccess: invalidate,
    });
}

export function useDeleteFindingLink() {
    const invalidate = useInvalidateHistory();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/finding-history/links/${id}`); },
        onSuccess: invalidate,
    });
}

/** Manual linking: earlier findings of the client matching a title or "F04". */
export function useSearchEarlierFindings(findingId: string | undefined, q: string) {
    const term = q.trim();
    return useQuery({
        queryKey: [KEY, findingId, 'search', term],
        queryFn: async () => (await api.get<{ items: FindingSuggestion[] }>(
            `/finding-history/findings/${findingId}/search`, { params: { q: term, limit: 8 } })).data.items,
        enabled: !!findingId && term.length >= 2,
        staleTime: 30_000,
        placeholderData: (prev) => prev,
    });
}
