import { useQuery, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query';
import api from '../api';
import { linkMutationHook } from './use-entity-links';
import type { ListEnvelope } from '@/lib/fetch-page';
import { fetchPage } from '../fetch-page';

export interface CleanupArtifact {
    id: string;
    engagement_id: string;
    title: string;
    artifact_type: 'SSH_KEY' | 'FILE' | 'ACCOUNT' | 'PERMISSION' | 'BACKDOOR' | 'IMPLANT' | 'OTHER';
    status: 'PENDING' | 'CLEANED' | 'PARTIALLY_CLEANED' | 'NOT_APPLICABLE';
    location?: string;
    description?: string;
    cleanup_notes?: string;
    classification_level?: string | null;
    classification_suffix?: string | null;
    cleaned_at?: string;
    cleaned_by?: string;
    cleaned_by_username?: string | null;
    cleaned_by_full_name?: string | null;
    cleaned_by_profile_photo?: string | null;
    created_at: string;
    updated_at: string;
    created_by: string;
    created_by_username?: string;
    created_by_full_name?: string;
    created_by_profile_photo?: string;
    updated_by?: string;
    findings?: { id: string; title: string; severity: string }[];
    testcases?: { id: string; title: string }[];
    assets?: { id: string; name: string; identifier: string }[];
}

/** Query parameters of ``GET /cleanup-artifacts`` for one server page. */
export interface CleanupPageParams {
    engagement_id: string;
    q?: string;
    status?: string[];
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
}

/** One page of cleanup artifacts and the total matching. Under
 *  ['cleanup-artifacts', 'engagement', id], so the cleanup mutations'
 *  ['cleanup-artifacts'] invalidation refreshes it. */
export function useCleanupArtifactsPage(params: CleanupPageParams) {
    return useQuery({
        queryKey: ['cleanup-artifacts', 'engagement', params.engagement_id, 'page', params],
        queryFn: () => fetchPage<CleanupArtifact>('/cleanup-artifacts', { ...params }),
        enabled: !!params.engagement_id,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

/** The engagement's cleanup count, in all and by status. */
export function useCleanupFacets(engagementId: string) {
    return useQuery({
        queryKey: ['cleanup-artifacts', 'engagement', engagementId, 'facets'],
        queryFn: async () => {
            const { data } = await api.get<{ total: number; statuses: Record<string, number> }>('/cleanup-artifacts/facets', {
                params: { engagement_id: engagementId },
            });
            return data;
        },
        enabled: !!engagementId,
        staleTime: 30_000,
    });
}

export function useCleanupArtifacts(engagementId: string, enabled: boolean = true) {
    return useQuery({
        queryKey: ['cleanup-artifacts', 'engagement', engagementId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<CleanupArtifact>>(`/cleanup-artifacts?engagement_id=${engagementId}`);
            return data.items;
        },
        enabled: !!engagementId && enabled,
    });
}

export function useCleanupArtifact(id: string | undefined) {
    return useQuery({
        queryKey: ['cleanup-artifacts', id],
        queryFn: async () => {
            const { data } = await api.get<CleanupArtifact>(`/cleanup-artifacts/${id}`);
            return data;
        },
        enabled: !!id,
    });
}

export type CleanupArtifactCreate = Pick<CleanupArtifact, 'engagement_id' | 'title' | 'artifact_type' | 'status'>
    & Partial<Pick<CleanupArtifact, 'location' | 'description' | 'cleanup_notes' | 'classification_level' | 'classification_suffix'>>;

/** Refresh every cleanup list / facet / detail, and the engagement's tab
 *  counts (cleanup / cleanup_pending). Without an engagement id (delete only
 *  knows the artifact id) every engagement's counts are refreshed. */
function invalidateCleanup(queryClient: QueryClient, engagementId?: string) {
    queryClient.invalidateQueries({ queryKey: ['cleanup-artifacts'] });
    if (engagementId) {
        queryClient.invalidateQueries({ queryKey: ['engagements', engagementId, 'counts'] });
    } else {
        queryClient.invalidateQueries({ queryKey: ['engagements'], predicate: (q) => q.queryKey[2] === 'counts' });
    }
}

export function useCreateCleanupArtifact() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (data: CleanupArtifactCreate) => {
            const { data: result } = await api.post<CleanupArtifact>('/cleanup-artifacts', data);
            return result;
        },
        onSuccess: (data) => invalidateCleanup(queryClient, data.engagement_id),
    });
}

export function useUpdateCleanupArtifact() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...data }: { id: string } & Partial<CleanupArtifact>) => {
            const { data: result } = await api.put<CleanupArtifact>(`/cleanup-artifacts/${id}`, data);
            return result;
        },
        onSuccess: (data) => {
            invalidateCleanup(queryClient, data.engagement_id);
            queryClient.invalidateQueries({ queryKey: ['remediation-summary'] });
        },
    });
}

export function useDeleteCleanupArtifact() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/cleanup-artifacts/${id}`);
        },
        onSuccess: () => invalidateCleanup(queryClient),
    });
}

export const useLinkCleanupToFinding = linkMutationHook<{ artifactId: string; findingId: string }>('post', p => `/cleanup-artifacts/${p.artifactId}/findings/${p.findingId}`);

export const useUnlinkCleanupFromFinding = linkMutationHook<{ artifactId: string; findingId: string }>('delete', p => `/cleanup-artifacts/${p.artifactId}/findings/${p.findingId}`);

export const useLinkCleanupToTestCase = linkMutationHook<{ artifactId: string; testcaseId: string }>('post', p => `/cleanup-artifacts/${p.artifactId}/testcases/${p.testcaseId}`);

export const useUnlinkCleanupFromTestCase = linkMutationHook<{ artifactId: string; testcaseId: string }>('delete', p => `/cleanup-artifacts/${p.artifactId}/testcases/${p.testcaseId}`);

export const useLinkCleanupToAsset = linkMutationHook<{ artifactId: string; assetId: string }>('post', p => `/cleanup-artifacts/${p.artifactId}/assets/${p.assetId}`);

export const useUnlinkCleanupFromAsset = linkMutationHook<{ artifactId: string; assetId: string }>('delete', p => `/cleanup-artifacts/${p.artifactId}/assets/${p.assetId}`);

