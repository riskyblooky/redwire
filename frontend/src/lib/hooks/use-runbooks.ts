import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { fetchAllPages } from '../fetch-all';

export interface RunbookItemTemplate {
    id: string;
    title: string;
    category: string;
    description: string;
    steps: string | null;
    expected_result: string | null;
    /** ARCHIVED: this runbook still uses a retired template. */
    status?: import('@/lib/types').TemplateStatus;
}

export interface RunbookItem {
    id: string;
    runbook_id: string;
    template_id: string;
    parent_id: string | null;
    sort_order: number;
    template: RunbookItemTemplate | null;
}

import type { TemplateStatus } from '@/lib/types';
export type { TemplateStatus };

export interface Runbook {
    id: string;
    name: string;
    description: string | null;
    runbook_type: string | null;
    usage_count: number;
    items: RunbookItem[];
    created_at: string;
    updated_at: string;
    created_by: string;
    updated_by: string | null;
    status: TemplateStatus;
    submitted_at: string | null;
    published_at: string | null;
    published_by: string | null;
    review_note: string | null;
}

export interface RunbookItemCreate {
    template_id: string;
    temp_key: string;
    parent_temp_key: string | null;
    sort_order: number;
}

export interface RunbookCreate {
    name: string;
    description?: string;
    runbook_type?: string;
    items: RunbookItemCreate[];
}

export interface RunbookUpdate {
    name?: string;
    description?: string;
    runbook_type?: string | null;  // null clears
    items?: RunbookItemCreate[];
}

export interface RunbookPageParams {
    q?: string;
    runbook_type?: string;
    status?: string;
    mine_only?: boolean;
    /** Never applied and no record made from it. */
    unused?: boolean;
    /** Not updated in the last 12 months. */
    stale?: boolean;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    page?: number;
    pageSize?: number;
}

/** Server-paged + server-searched runbooks. Returns { items, total }. */
export function useRunbooksPaged(params: RunbookPageParams = {}) {
    const { q, runbook_type, status, mine_only, unused, stale, sort_by = 'name', sort_order = 'asc', page = 1, pageSize = 20 } = params;
    return useQuery({
        queryKey: ['runbooks', 'paged', { q, runbook_type, status, mine_only, unused, stale, sort_by, sort_order, page, pageSize }],
        queryFn: async () => {
            const res = await api.get<ListEnvelope<Runbook>>('/runbooks', {
                params: {
                    q: q?.trim() || undefined,
                    runbook_type: runbook_type || undefined,
                    status: status && status !== 'ALL' ? status : undefined,
                    mine: mine_only || undefined,
                    unused: unused || undefined,
                    stale: stale || undefined,
                    sort_by, sort_order,
                    skip: (Math.max(1, page) - 1) * pageSize,
                    limit: pageSize,
                },
            });
            return { items: res.data.items, total: res.data.total };
        },
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

export function useRunbooks(enabled: boolean = true) {
    return useQuery({
        queryKey: ['runbooks'],
        staleTime: 30_000,
        queryFn: async () => {
            // Every page: a bare request returned the first 100.
            return await fetchAllPages<Runbook>('/runbooks');
        },
        enabled,
    });
}

export function useRunbook(id?: string) {
    return useQuery({
        queryKey: ['runbooks', 'detail', id],
        queryFn: async () => {
            const { data } = await api.get<Runbook>(`/runbooks/${id}`);
            return data;
        },
        enabled: !!id,
    });
}

export function useCreateRunbook() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (runbook: RunbookCreate) => {
            const { data } = await api.post<Runbook>('/runbooks', runbook);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['runbooks'] });
        },
    });
}

export function useUpdateRunbook() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...runbook }: { id: string } & RunbookUpdate) => {
            const { data } = await api.put<Runbook>(`/runbooks/${id}`, runbook);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['runbooks'] });
            queryClient.invalidateQueries({ queryKey: ['runbooks', 'detail', variables.id] });
        },
    });
}

export function useDeleteRunbook() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/runbooks/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['runbooks'] });
        },
    });
}

function rbAction(action: 'submit' | 'withdraw' | 'approve' | 'reject' | 'unpublish' | 'archive' | 'unarchive') {
    return function useRunbookAction() {
        const queryClient = useQueryClient();
        return useMutation({
            mutationFn: async (args: { id: string; review_note?: string; expected_updated_at?: string }) => {
                let body: Record<string, string> | undefined;
                if (action === 'reject') {
                    body = { review_note: args.review_note ?? '' };
                } else if (action === 'approve' && args.expected_updated_at) {
                    // GHSA-9cvp-w26m-49j9: pin the approval to the exact row revision the reviewer read.
                    body = { expected_updated_at: args.expected_updated_at };
                }
                const { data } = await api.post<Runbook>(`/runbooks/${args.id}/${action}`, body);
                return data;
            },
            onSuccess: (_data, variables) => {
                queryClient.invalidateQueries({ queryKey: ['runbooks'] });
                queryClient.invalidateQueries({ queryKey: ['runbooks', 'detail', variables.id] });
            },
        });
    };
}

export const useSubmitRunbook = rbAction('submit');
export const useWithdrawRunbook = rbAction('withdraw');
export const useApproveRunbook = rbAction('approve');
export const useRejectRunbook = rbAction('reject');
export const useUnpublishRunbook = rbAction('unpublish');
export const useArchiveRunbook = rbAction('archive');
export const useUnarchiveRunbook = rbAction('unarchive');

export function useApplyRunbook() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ runbookId, engagementId, parentTestcaseId, itemIds }: {
            runbookId: string;
            engagementId: string;
            /** Nest the created test cases under this one (same engagement). */
            parentTestcaseId?: string;
            /** Only these runbook items (omit for all). A left-out item is
             *  skipped; its chosen descendants attach to the nearest chosen
             *  ancestor, else the parent test case / top level. */
            itemIds?: string[];
        }) => {
            const { data } = await api.post<void>(`/runbooks/${runbookId}/apply/${engagementId}`, {
                parent_testcase_id: parentTestcaseId ?? null,
                ...(itemIds ? { item_ids: itemIds } : {}),
            });
            return data;
        },
        onSuccess: (_data, vars) => {
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', vars.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['stats'] });
            queryClient.invalidateQueries({ queryKey: ['attack-graph', vars.engagementId] });
        },
    });
}
