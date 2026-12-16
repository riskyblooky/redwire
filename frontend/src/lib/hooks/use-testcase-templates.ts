import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { fetchAllPages } from '../fetch-all';

export type TestCaseCategory = string;
import type { TemplateStatus } from '@/lib/types';
export type { TemplateStatus };

export interface TestCaseTemplate {
    id: string;
    title: string;
    category: TestCaseCategory;
    description: string;
    steps: string | null;
    expected_result: string | null;
    /** Internal-only operator notes (markdown): never copied onto a test case or into reports. */
    internal_notes: string | null;
    attack_technique_ids: string[];
    usage_count: number;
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

export interface TestCaseTemplateCreate {
    title: string;
    category: TestCaseCategory;
    description: string;
    steps?: string | null;  // null clears on update
    expected_result?: string | null;
    internal_notes?: string | null;
    attack_technique_ids?: string[];
}

export function useTestCaseTemplate(id?: string) {
    return useQuery({
        queryKey: ['testcase-templates', 'detail', id],
        queryFn: async () => {
            const { data } = await api.get<TestCaseTemplate>(`/testcase-templates/${id}`);
            return data;
        },
        enabled: !!id,
    });
}

export interface TestCaseTemplatePageParams {
    q?: string;
    category?: string;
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

/** Server-paged + server-searched test-case templates. Returns { items, total }. */
export function useTestCaseTemplatesPaged(params: TestCaseTemplatePageParams = {}) {
    const { q, category, status, mine_only, unused, stale, sort_by = 'title', sort_order = 'asc', page = 1, pageSize = 20 } = params;
    return useQuery({
        queryKey: ['testcase-templates', 'paged', { q, category, status, mine_only, unused, stale, sort_by, sort_order, page, pageSize }],
        queryFn: async () => {
            const res = await api.get<ListEnvelope<TestCaseTemplate>>('/testcase-templates', {
                params: {
                    q: q?.trim() || undefined,
                    category: category && category !== 'all' ? category : undefined,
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

export function useTestCaseTemplates(category?: string) {
    return useQuery({
        queryKey: ['testcase-templates', category],
        staleTime: 30_000,
        queryFn: async () => {
            // Every page: the template picker stopped at the default 100.
            return fetchAllPages<TestCaseTemplate>('/testcase-templates', category ? { category } : {});
        },
    });
}

export function useCreateTestCaseTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (template: TestCaseTemplateCreate) => {
            const { data } = await api.post<TestCaseTemplate>('/testcase-templates', template);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['testcase-templates'] });
        },
    });
}

export function useUpdateTestCaseTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...template }: { id: string } & Partial<TestCaseTemplateCreate>) => {
            const { data } = await api.put<TestCaseTemplate>(`/testcase-templates/${id}`, template);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['testcase-templates'] });
            queryClient.invalidateQueries({ queryKey: ['testcase-templates', 'detail', variables.id] });
        },
    });
}

export function useDeleteTestCaseTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/testcase-templates/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['testcase-templates'] });
        },
    });
}

function tcAction(action: 'submit' | 'withdraw' | 'approve' | 'reject' | 'unpublish' | 'archive' | 'unarchive') {
    return function useTestCaseTemplateAction() {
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
                const { data } = await api.post<TestCaseTemplate>(`/testcase-templates/${args.id}/${action}`, body);
                return data;
            },
            onSuccess: (_data, variables) => {
                queryClient.invalidateQueries({ queryKey: ['testcase-templates'] });
                queryClient.invalidateQueries({ queryKey: ['testcase-templates', 'detail', variables.id] });
            },
        });
    };
}

export const useSubmitTestCaseTemplate = tcAction('submit');
export const useWithdrawTestCaseTemplate = tcAction('withdraw');
export const useApproveTestCaseTemplate = tcAction('approve');
export const useRejectTestCaseTemplate = tcAction('reject');
export const useUnpublishTestCaseTemplate = tcAction('unpublish');
export const useArchiveTestCaseTemplate = tcAction('archive');
export const useUnarchiveTestCaseTemplate = tcAction('unarchive');
