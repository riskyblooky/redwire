import { useQuery, useMutation, useQueryClient, type QueryClient, type UseMutationOptions } from '@tanstack/react-query';
import api from '../api';
import { useEngagementViewGate } from './use-permissions';
import { invalidateLinkedLists } from './use-entity-links';
import { fetchAllPages } from '../fetch-all';
import { fetchPage } from '../fetch-page';
import { Asset, Evidence } from '../types';
import type { Tag } from './use-tags';
import type { CleanupArtifact } from './use-cleanup-artifacts';

export interface Finding {
    custom_fields?: Record<string, unknown>;
    id: string;
    engagement_id: string;
    /** Set by the global list (GET /<list>) for its Engagement / Client columns. */
    engagement_name?: string | null;
    client_id?: string | null;
    client_name?: string | null;
    title: string;
    category: string | null;
    description: string;
    severity: string;
    status: string;
    impact: string | null;
    technical_details: string | null;
    steps_to_reproduce: string | null;
    mitigations: string | null;
    /** How to confirm the fix: the check that shows the issue is gone (markdown, printed in reports). */
    fix_verification: string | null;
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
    /** The last status transition (creation counts). */
    status_changed_at?: string | null;
    /** When it last entered a resolved status; null while open. */
    closed_at?: string | null;
    /** The finding template it was created from. */
    source_template_id?: string | null;
    /** The template's revision when this was made from it. */
    source_template_revision?: number | null;
    /** Permanent report number (3 = F03), fixed when a report holding the
     *  finding was issued; null until then. */
    report_number?: number | null;
    report_number_frozen_at?: string | null;
    /** The issued report's name when the number was fixed. */
    report_number_frozen_in?: string | null;
    evidence?: Evidence[];
    asset_ids: string[];
    /** Linked assets (schemas/finding.py FindingLinkedAssetResponse): the asset plus its selected ports. */
    assets?: Array<Asset & { port_ids?: string[] | null }>;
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
    fix_verification?: string;
    references?: string;
    cvss_score?: number;
    cvss_vector?: string;
    classification_level?: string | null;
    classification_suffix?: string | null;
    asset_ids?: string[];
    tag_ids?: string[];
    testcase_id?: string;
    attack_technique_ids?: string[];
    /** The template the form was filled from (picker): recorded for recurring-finding analytics. */
    template_id?: string;
    /** "Create finding from this" on an intel item: linked to the new finding (needs intel_edit). */
    intel_item_id?: string;
}

// Optional text the edit form can clear: send null to clear (undefined
// means "leave unchanged" — the backend updates only fields that are sent).
type ClearableFindingField = 'category' | 'impact' | 'technical_details' | 'steps_to_reproduce'
    | 'mitigations' | 'fix_verification' | 'references' | 'cvss_vector' | 'cvss_score';

export interface FindingUpdate extends Omit<Partial<FindingCreate>, ClearableFindingField | 'template_id' | 'intel_item_id'> {
    id: string;
    status?: string;
    category?: string | null;
    cvss_score?: number | null;
    impact?: string | null;
    technical_details?: string | null;
    steps_to_reproduce?: string | null;
    mitigations?: string | null;
    fix_verification?: string | null;
    references?: string | null;
    cvss_vector?: string | null;
    asset_port_ids?: Record<string, string[]>;
    score_model?: string;
    score_inputs?: Record<string, unknown>;
    /** A template applied on the edit page: re-links the finding to it (omit = keep the link). */
    template_id?: string;
}

import type { TemplateStatus } from '@/lib/types';
export type { TemplateStatus };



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
export type FindingListItem = Omit<Finding, 'impact' | 'technical_details' | 'steps_to_reproduce' | 'mitigations'
    | 'fix_verification' | 'references'>;

/** Query parameters of ``GET /findings`` for one server page. */
export interface FindingPageParams {
    /** One engagement (the engagement tabs) or several (the global list's filter). */
    engagement_id?: string | string[];
    /** Client ids; with include_descendants (default true) their sub-clients too. */
    client_id?: string[];
    include_descendants?: boolean;
    q?: string;
    severity?: string[];
    status?: string[];
    category?: string[];
    tag?: string[];
    /** Creator username contains (the engagement tab's "by" box). */
    created_by?: string;
    /** Creator user ids; any of them (the global list's created-by chip). */
    created_by_id?: string[];
    created_after?: string;
    created_before?: string;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
}

/** One page of findings plus the total matching the filters. Keeps the
 *  current page on screen while the next one loads. */
export function useFindingsPage(params: FindingPageParams, enabled: boolean = true) {
    const allowed = useEngagementViewGate(typeof params.engagement_id === 'string' ? params.engagement_id : undefined, 'finding_view');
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
        onSuccess: (data) => invalidateUpdatedFinding(queryClient, data),
    });
}

/** Everything a finding update can change: finding lists and detail, the
 *  engagement (counts), lists that show its title, its version history and
 *  the remediation summary. */
function invalidateUpdatedFinding(queryClient: QueryClient, data: Finding) {
    queryClient.invalidateQueries({ queryKey: ['findings'] });
    queryClient.invalidateQueries({ queryKey: ['findings', data.id] });
    queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id] });
    // Vault / cleanup / evidence lists show the finding's title.
    invalidateLinkedLists(queryClient, data.engagement_id);
    queryClient.invalidateQueries({ queryKey: ['versions', 'finding', data.id] });
    queryClient.invalidateQueries({ queryKey: ['remediation-summary'] });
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
            invalidateLinkedLists(queryClient);
        },
    });
}


// Tags live in use-tags.ts; re-exported for the existing importers.
export { useTags } from './use-tags';

/** Per-finding remediation progress (assets remediated) and cleanup for an engagement. */
/** A finding's asset on the remediation board (schemas/finding.py RemediationAsset). */
export interface RemediationAsset {
    id: string;
    name: string;
    identifier: string;
    asset_type: string;
    remediated: boolean;
    remediated_at?: string | null;
    remediated_by?: string | null;
    remediated_by_username?: string | null;
    remediated_by_full_name?: string | null;
    remediated_by_profile_photo?: string | null;
}

/** schemas/finding.py RemediationFinding. */
export interface RemediationFinding {
    id: string;
    title: string;
    severity: string;
    status: string;
    cvss_score: number | null;
    score_outcome: string | null;
    category: string | null;
    created_at: string;
    total_assets: number;
    remediated_assets: number;
    remediation_pct: number;
    assets: RemediationAsset[];
    tags: Array<{ id: string; name: string; color: string | null }>;
    unresolved_thread_count: number;
}

/** schemas/finding.py RemediationLinkedAsset. */
export interface RemediationLinkedAsset {
    id: string;
    name: string;
    identifier: string | null;
    asset_type: string | null;
}

/**
 * schemas/finding.py RemediationCleanup. Optional fields follow
 * CleanupArtifact's convention (absent or null when unset).
 */
export interface RemediationCleanup extends Pick<CleanupArtifact, 'id' | 'title' | 'status' | 'location' | 'description' | 'cleanup_notes' | 'cleaned_at'> {
    artifact_type?: CleanupArtifact['artifact_type'];
    linked_assets: RemediationLinkedAsset[];
}

/** schemas/finding.py RemediationTotals. */
export interface RemediationTotals {
    total_findings: number;
    by_status: Record<string, number>;
    by_severity: Record<string, number>;
    total_assets: number;
    remediated_assets: number;
    overall_remediation_pct: number;
}

/** GET /findings/remediation-summary (schemas/finding.py RemediationSummary). */
export interface RemediationSummary {
    engagement: { id: string; name: string };
    summary: RemediationTotals;
    findings: RemediationFinding[];
    cleanup_artifacts: RemediationCleanup[];
}

export function useRemediationSummary(engagementId: string | undefined) {
    return useQuery({
        queryKey: ['remediation-summary', engagementId],
        queryFn: async () => (await api.get<RemediationSummary>('/findings/remediation-summary', { params: { engagement_id: engagementId } })).data,
        enabled: !!engagementId,
        staleTime: 30_000,
    });
}

export interface AssetRemediationVars { findingId: string; assetId: string; remediated: boolean }
export interface AssetRemediationResult { remediated: boolean; [k: string]: unknown }

/** Mark one of a finding's assets remediated, or reopen it. */
export async function setAssetRemediation(
    { findingId, assetId, remediated }: AssetRemediationVars,
): Promise<AssetRemediationResult> {
    const { data } = await api.post(`/findings/${findingId}/assets/${assetId}/${remediated ? 'remediate' : 'reopen'}`);
    return data;
}

/**
 * Remediate / reopen one of a finding's assets. Whatever the caller adds
 * (optimistic update, toasts, prompts), every view that shows remediation
 * is refreshed afterwards: the finding, finding lists and the remediation
 * summary.
 */
export function useSetAssetRemediation<TContext = unknown>(
    options: Omit<UseMutationOptions<AssetRemediationResult, Error, AssetRemediationVars, TContext>, 'mutationFn'> = {},
) {
    const queryClient = useQueryClient();
    return useMutation<AssetRemediationResult, Error, AssetRemediationVars, TContext>({
        ...options,
        mutationFn: setAssetRemediation,
        onSettled: (...args) => {
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['remediation-summary'] });
            return options.onSettled?.(...args);
        },
    });
}

export interface RemediateFindingVars {
    findingId: string;
    /** The remediation-target status to move the finding to. */
    status: string;
    /** Assets to mark remediated first (default: none). */
    assetIds?: string[];
}

/**
 * Move a finding to the remediation status, optionally marking the given
 * assets remediated first. Callers add their own toasts / prompts via
 * `options`; the finding, finding lists and remediation summary refresh
 * afterwards either way (a failure can land part-way through the assets).
 */
export function useRemediateFinding(
    options: Omit<UseMutationOptions<Finding, Error, RemediateFindingVars>, 'mutationFn'> = {},
) {
    const queryClient = useQueryClient();
    return useMutation<Finding, Error, RemediateFindingVars>({
        ...options,
        mutationFn: async ({ findingId, status, assetIds = [] }) => {
            for (const assetId of assetIds) {
                await setAssetRemediation({ findingId, assetId, remediated: true });
            }
            const { data } = await api.put<Finding>(`/findings/${findingId}`, { status });
            return data;
        },
        onSettled: (...args) => {
            const [data] = args;
            if (data) {
                invalidateUpdatedFinding(queryClient, data);
            } else {
                queryClient.invalidateQueries({ queryKey: ['findings'] });
                queryClient.invalidateQueries({ queryKey: ['remediation-summary'] });
            }
            return options.onSettled?.(...args);
        },
    });
}
