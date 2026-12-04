import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { useEngagementViewGate } from './use-permissions';
import { fetchAllPages } from '../fetch-all';
import { fetchPage } from '../fetch-page';
import { Asset, Evidence } from '../types';
import type { Tag } from './use-tags';

export interface Finding {
    custom_fields?: Record<string, unknown>;
    id: string;
    engagement_id: string;
    title: string;
    category: string | null;
    description: string;
    severity: string;
    status: string;
    impact: string | null;
    technical_details: string | null;
    steps_to_reproduce: string | null;
    mitigations: string | null;
    references: string | null;
    cvss_score: number | null;
    cvss_vector: string | null;
    score_model?: string | null;
    score_inputs?: Record<string, unknown> | null;
    /** Categorical models' outcome label (e.g. "Extremely High"); their
     *  cvss_score is only a nominal sort key. Null for numeric models. */
    score_outcome?: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    created_by: string;
    created_at: string;
    updated_at: string;
    evidence?: Evidence[];
    asset_ids: string[];
    assets?: Asset[];
    unresolved_thread_count?: number;
    created_by_username?: string;
    created_by_full_name?: string;
    created_by_profile_photo?: string;
    tags?: Tag[];
    testcases?: { id: string; title: string }[];
    vault_items?: { id: string; name: string; item_type: string }[];
    cleanup_artifacts?: { id: string; title: string; artifact_type: string; status: string }[];
    attack_technique_ids?: string[];
}



export interface FindingCreate {
    custom_fields?: Record<string, unknown>;
    engagement_id: string;
    title: string;
    category?: string;
    description: string;
    severity: string;
    impact?: string;
    technical_details?: string;
    steps_to_reproduce?: string;
    mitigations?: string;
    references?: string;
    cvss_score?: number;
    cvss_vector?: string;
    classification_level?: string | null;
    classification_suffix?: string | null;
    asset_ids?: string[];
    tag_ids?: string[];
    testcase_id?: string;
    attack_technique_ids?: string[];
}

// Optional text the edit form can clear: send null to clear (undefined
// means "leave unchanged" — the backend updates only fields that are sent).
type ClearableFindingField = 'category' | 'impact' | 'technical_details' | 'steps_to_reproduce'
    | 'mitigations' | 'references' | 'cvss_vector' | 'cvss_score';

export interface FindingUpdate extends Omit<Partial<FindingCreate>, ClearableFindingField> {
    id: string;
    status?: string;
    category?: string | null;
    cvss_score?: number | null;
    impact?: string | null;
    technical_details?: string | null;
    steps_to_reproduce?: string | null;
    mitigations?: string | null;
    references?: string | null;
    cvss_vector?: string | null;
    asset_port_ids?: Record<string, string[]>;
    score_model?: string;
    score_inputs?: Record<string, unknown>;
}

import type { TemplateStatus } from '@/lib/types';
export type { TemplateStatus };

export interface FindingTemplate {
    id: string;
    title: string;
    category: string | null;
    description: string;
    impact: string | null;
    mitigations: string | null;
    references: string | null;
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


// The findings list is rendered as a single list and its counts / severity
// breakdowns are computed client-side from the whole array, so we need the full
// set — not the endpoint's default page of 100. 500 is the backend's
// MAX_LIST_LIMIT (its own sanctioned ceiling); request it explicitly so the
// list doesn't silently truncate at 100 with no paging control to reveal the rest.
export function useFindings(params?: { engagement_id?: string; severity?: string; status?: string }, enabled: boolean = true) {
    const allowed = useEngagementViewGate(params?.engagement_id, 'finding_view');
    return useQuery({
        queryKey: ['findings', params],
        queryFn: async () => {
            // Every page: one request stopped at 500 findings.
            return fetchAllPages<FindingListItem>('/findings', { ...params });
        },
        enabled: enabled && allowed,
        staleTime: 30_000,
    });
}

/** A row of ``GET /findings``: the long report sections are left out
 *  (backend FINDING_LIST_OMITS); fetch the finding (useFinding) for them. */
export type FindingListItem = Omit<Finding, 'impact' | 'technical_details' | 'steps_to_reproduce' | 'mitigations' | 'references'>;

/** Query parameters of ``GET /findings`` for one server page. */
export interface FindingPageParams {
    engagement_id?: string;
    q?: string;
    severity?: string[];
    status?: string[];
    category?: string[];
    tag?: string[];
    created_by?: string;
    created_after?: string;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
}

/** One page of findings plus the total matching the filters. Keeps the
 *  current page on screen while the next one loads. */
export function useFindingsPage(params: FindingPageParams, enabled: boolean = true) {
    const allowed = useEngagementViewGate(params.engagement_id, 'finding_view');
    return useQuery({
        queryKey: ['findings', 'page', params],
        queryFn: () => fetchPage<FindingListItem>('/findings', { ...params }),
        enabled: enabled && allowed,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

/** The unfiltered total in scope and the categories in use, for a paged
 *  findings list's "N of M" and its category filter. */
export function useFindingFacets(engagementId?: string) {
    const allowed = useEngagementViewGate(engagementId, 'finding_view');
    return useQuery({
        enabled: allowed,
        queryKey: ['findings', 'facets', engagementId ?? null],
        queryFn: async () => {
            const { data } = await api.get<{ total: number; categories: string[] }>('/findings/facets', {
                params: engagementId ? { engagement_id: engagementId } : {},
            });
            return data;
        },
        staleTime: 30_000,
    });
}

export function useFinding(id: string) {
    return useQuery({
        queryKey: ['findings', id],
        queryFn: async () => {
            const { data } = await api.get<Finding>(`/findings/${id}`);
            return data;
        },
        enabled: !!id,
        staleTime: 30_000,
    });
}

export function useCreateFinding() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (finding: FindingCreate) => {
            const { data } = await api.post<Finding>('/findings', finding);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id] });
        },
    });
}

export function useUpdateFinding() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, ...finding }: FindingUpdate) => {
            const { data } = await api.put<Finding>(`/findings/${id}`, finding);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['findings', data.id] });
            queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id] });
            queryClient.invalidateQueries({ queryKey: ['versions', 'finding', data.id] });
            queryClient.invalidateQueries({ queryKey: ['remediation-summary'] });
        },
    });
}

export function useDeleteFinding() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/findings/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
        },
    });
}

// Finding Templates Hooks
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
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    page?: number;       // 1-based
    pageSize?: number;
}

/** Server-paged + server-searched finding templates. Returns { items, total };
 *  total counts every match so the UI can page the full set. */
export function useFindingTemplatesPaged(params: TemplatePageParams = {}) {
    const { q, category, status, mine_only, sort_by = 'title', sort_order = 'asc', page = 1, pageSize = 20 } = params;
    return useQuery({
        queryKey: ['finding-templates', 'paged', { q, category, status, mine_only, sort_by, sort_order, page, pageSize }],
        queryFn: async () => {
            const res = await api.get<ListEnvelope<FindingTemplate>>('/finding-templates', {
                params: {
                    q: q?.trim() || undefined,
                    category: category && category !== 'all' ? category : undefined,
                    status: status && status !== 'ALL' ? status : undefined,
                    mine: mine_only || undefined,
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
    attack_technique_ids?: string[];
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

// Tags live in use-tags.ts; re-exported for the existing importers.
export { useTags } from './use-tags';

/** Per-finding remediation progress (assets remediated) and cleanup for an engagement. */
export function useRemediationSummary(engagementId: string | undefined) {
    return useQuery({
        queryKey: ['remediation-summary', engagementId],
        queryFn: async () => (await api.get('/findings/remediation-summary', { params: { engagement_id: engagementId } })).data,
        enabled: !!engagementId,
        staleTime: 30_000,
    });
}

/** Mark one of a finding's assets remediated, or reopen it. */
export async function setAssetRemediation(
    { findingId, assetId, remediated }: { findingId: string; assetId: string; remediated: boolean },
) {
    const { data } = await api.post(`/findings/${findingId}/assets/${assetId}/${remediated ? 'remediate' : 'reopen'}`);
    return data;
}
