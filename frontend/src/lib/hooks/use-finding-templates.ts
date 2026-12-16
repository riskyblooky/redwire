/**
 * Finding template library hooks (the testcase twin is use-testcase-templates.ts).
 */
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import type { TemplateStatus } from '../types';
import { fetchAllPages } from '../fetch-all';

export interface FindingTemplate {
    id: string;
    title: string;
    category: string | null;
    description: string;
    impact: string | null;
    mitigations: string | null;
    references: string | null;
    /** Internal-only operator notes (markdown): never copied onto a finding or into reports. */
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
    // Defaults the picker pre-fills on a new finding (null: the form's own).
    default_severity: string | null;
    default_cvss_score: number | null;
    default_cvss_vector: string | null;
    default_score_model: string | null;
    default_score_inputs: Record<string, unknown> | null;
    default_tag_ids: string[];
}

export function useFindingTemplate(id?: string) {
    return useQuery({
        queryKey: ['finding-templates', 'detail', id],
        queryFn: async () => {
            const { data } = await api.get<FindingTemplate>(`/finding-templates/${id}`);
            return data;
        },
        enabled: !!id,
        staleTime: 60_000,
    });
}

export interface TemplatePageParams {
    q?: string;
    category?: string;   // 'all' or '' => omitted
    status?: string;     // 'ALL' or '' => omitted
    mine_only?: boolean;
    /** Never applied and no record made from it. */
    unused?: boolean;
    /** Not updated in the last 12 months. */
    stale?: boolean;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    page?: number;       // 1-based
    pageSize?: number;
}

/** Server-paged + server-searched finding templates. Returns { items, total };
 *  total counts every match so the UI can page the full set. */
export function useFindingTemplatesPaged(params: TemplatePageParams = {}) {
    const { q, category, status, mine_only, unused, stale, sort_by = 'title', sort_order = 'asc', page = 1, pageSize = 20 } = params;
    return useQuery({
        queryKey: ['finding-templates', 'paged', { q, category, status, mine_only, unused, stale, sort_by, sort_order, page, pageSize }],
        queryFn: async () => {
            const res = await api.get<ListEnvelope<FindingTemplate>>('/finding-templates', {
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
        placeholderData: (prev) => prev, // keep current page visible while the next loads
        staleTime: 30_000,
    });
}

export function useFindingTemplates(category?: string) {
    return useQuery({
        queryKey: ['finding-templates', category],
        queryFn: async () => {
            // Every page: the template picker stopped at the default 100.
            return fetchAllPages<FindingTemplate>('/finding-templates', category ? { category } : {});
        },
        staleTime: 60_000,
    });
}

// null clears an optional field on update; undefined leaves it unchanged.
export interface FindingTemplateInput {
    title?: string;
    description?: string;
    category?: string | null;
    impact?: string | null;
    mitigations?: string | null;
    references?: string | null;
    internal_notes?: string | null;
    attack_technique_ids?: string[];
    default_severity?: string | null;
    default_cvss_score?: number | null;
    default_cvss_vector?: string | null;
    default_score_model?: string | null;
    default_score_inputs?: Record<string, unknown> | null;
    default_tag_ids?: string[] | null;
}

export function useCreateFindingTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (template: FindingTemplateInput & { title: string; description: string }) => {
            const { data } = await api.post<FindingTemplate>('/finding-templates', template);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['finding-templates'] });
        },
    });
}

export function useUpdateFindingTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...template }: FindingTemplateInput & { id: string }) => {
            const { data } = await api.put<FindingTemplate>(`/finding-templates/${id}`, template);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['finding-templates'] });
            queryClient.invalidateQueries({ queryKey: ['finding-templates', 'detail', variables.id] });
        },
    });
}

export function useDeleteFindingTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/finding-templates/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['finding-templates'] });
        },
    });
}

function templateAction(action: 'submit' | 'withdraw' | 'approve' | 'reject' | 'unpublish' | 'archive' | 'unarchive') {
    return function useTemplateAction() {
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
                const { data } = await api.post<FindingTemplate>(`/finding-templates/${args.id}/${action}`, body);
                return data;
            },
            onSuccess: (_data, variables) => {
                queryClient.invalidateQueries({ queryKey: ['finding-templates'] });
                queryClient.invalidateQueries({ queryKey: ['finding-templates', 'detail', variables.id] });
            },
        });
    };
}

export const useSubmitFindingTemplate = templateAction('submit');
export const useWithdrawFindingTemplate = templateAction('withdraw');
export const useApproveFindingTemplate = templateAction('approve');
export const useRejectFindingTemplate = templateAction('reject');
export const useUnpublishFindingTemplate = templateAction('unpublish');
export const useArchiveFindingTemplate = templateAction('archive');
export const useUnarchiveFindingTemplate = templateAction('unarchive');
