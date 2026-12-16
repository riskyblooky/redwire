import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { useGlobalPermission } from './use-permissions';

// ── Types ───────────────────────────────────────────────────────

export interface IntelItem {
    id: string;
    title: string;
    content?: string;
    source?: string;
    source_url?: string;
    item_type: 'CVE' | 'ADVISORY' | 'ARTICLE' | 'ZINE' | 'EXPLOIT' | 'OTHER';
    severity?: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | 'INFO';
    cve_id?: string;
    published_at?: string;
    feed_id?: string;
    review_status: IntelReviewStatus;
    reviewed_by?: string | null;
    reviewed_at?: string | null;
    reviewed_by_username?: string | null;
    reviewed_by_full_name?: string | null;
    created_by?: string;
    created_at: string;
    updated_at: string;
    linked_count: number;
}

/** Team-wide triage state (one state for everyone, not per user). */
export type IntelReviewStatus = 'NEW' | 'REVIEWED' | 'DISMISSED';

import type { LinkedEntity } from '@/lib/types';
export type { LinkedEntity };

export interface IntelAttachment {
    id: string;
    intel_item_id: string;
    original_filename: string;
    file_size: number;
    mime_type?: string;
    created_by?: string;
    created_at: string;
}

export interface IntelItemDetail extends IntelItem {
    linked_findings: LinkedEntity[];
    linked_testcases: LinkedEntity[];
    linked_notes: LinkedEntity[];
    attachments: IntelAttachment[];
}

export interface IntelFeed {
    id: string;
    name: string;
    url: string;
    feed_type: string;
    enabled: boolean;
    verify_tls: boolean;
    /** Last successful fetch. */
    last_fetched_at?: string | null;
    /** Most recent failure (kept after a later success; compare the times). */
    last_error?: string | null;
    last_error_at?: string | null;
    item_count: number;
    created_at: string;
}

export type FeedHealth = 'disabled' | 'never' | 'failing' | 'ok';

/** A feed is failing while its last error is newer than its last success. */
export function feedHealth(feed: IntelFeed): FeedHealth {
    if (!feed.enabled) return 'disabled';
    if (feed.last_error_at && (!feed.last_fetched_at || feed.last_error_at > feed.last_fetched_at)) return 'failing';
    if (!feed.last_fetched_at) return 'never';
    return 'ok';
}

export interface IntelItemsResponse {
    items: IntelItem[];
    total: number;
}

// ── Intel Items ─────────────────────────────────────────────────

export function useIntelItems(params?: { q?: string; item_type?: string; severity?: string; review_status?: IntelReviewStatus; feed_id?: string; sort_by?: string; sort_order?: string; limit?: number; skip?: number }, enabled: boolean = true) {
    // Gated on intel_view (the API's check): no request that can only 403.
    const canView = useGlobalPermission('intel_view');
    return useQuery({
        queryKey: ['intel-items', params],
        enabled: enabled && canView,
        // The page's rows stay up while the next page (or infinite window) loads.
        placeholderData: (prev) => prev,
        queryFn: async () => {
            const { data } = await api.get<IntelItemsResponse>('/intel/items', { params });
            return data;
        },
        staleTime: 30_000,
    });
}

export function useIntelItem(id: string) {
    return useQuery({
        queryKey: ['intel-items', id],
        queryFn: async () => {
            const { data } = await api.get<IntelItemDetail>(`/intel/items/${id}`);
            return data;
        },
        enabled: !!id,
        staleTime: 30_000,
    });
}

export function useIntelByEntity(entityType: 'finding' | 'testcase' | 'note', entityId: string) {
    const canView = useGlobalPermission('intel_view');
    return useQuery({
        queryKey: ['intel-by-entity', entityType, entityId],
        queryFn: async () => {
            const { data } = await api.get<IntelItem[]>('/intel/by-entity', {
                params: { entity_type: entityType, entity_id: entityId },
            });
            return data;
        },
        enabled: !!entityId && canView,
        staleTime: 30_000,
    });
}

export function useCreateIntelItem() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (item: { title: string; content?: string; source?: string; source_url?: string; item_type?: string; severity?: string; cve_id?: string; published_at?: string }) => {
            const { data } = await api.post<IntelItem>('/intel/items', item);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
        },
    });
}

export type IntelItemInput = {
    title?: string; content?: string; source?: string; source_url?: string; item_type?: string;
    severity?: string | null; cve_id?: string | null;
};

export function useUpdateIntelItem() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, item }: { id: string; item: IntelItemInput }) => {
            const { data } = await api.put<IntelItem>(`/intel/items/${id}`, item);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-by-entity'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] }); // linked titles
        },
    });
}

/** Largest batch POST /intel/items/review-status takes (the list's max page). */
export const MAX_INTEL_REVIEW_BATCH = 500;

export function useSetIntelReviewStatus() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ ids, status }: { ids: string[]; status: IntelReviewStatus }) => {
            const { data } = await api.post<{ updated: number; review_status: IntelReviewStatus }>(
                '/intel/items/review-status', { intel_item_ids: ids, review_status: status });
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
        },
    });
}

/** The filters GET /intel/items takes, as the by-filter review's body. */
export interface IntelItemFilter {
    q?: string;
    item_type?: string[];
    severity?: string[];
    review_status?: IntelReviewStatus[];
    feed_id?: string[];
}

/** Set the review state of every item matching ``filter`` (one UPDATE server-side). */
export function useSetIntelReviewStatusByFilter() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ filter, status }: { filter: IntelItemFilter; status: IntelReviewStatus }) => {
            const { data } = await api.post<{ updated: number; review_status: IntelReviewStatus }>(
                '/intel/items/review-status/by-filter', { filter, review_status: status });
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
        },
    });
}

export function useDeleteIntelItem() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/intel/items/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] }); // findings / test cases show linked titles
        },
    });
}

/** Linked intel + infra items per finding / test case for the engagement,
 * in one request. Every row shares this one query key (so it dedupes to a
 * single fetch) instead of each row hitting /intel/by-entity + /infra/by-entity. */
export interface EngagementIntelInfraLinks {
    intel: {
        finding: Record<string, { id: string; title: string }[]>;
        testcase: Record<string, { id: string; title: string }[]>;
    };
    infra: {
        finding: Record<string, { id: string; name: string }[]>;
        testcase: Record<string, { id: string; name: string }[]>;
    };
}

export function useEngagementIntelInfraLinks(engagementId: string, enabled: boolean = true) {
    return useQuery<EngagementIntelInfraLinks>({
        queryKey: ['intel-infra-links', 'engagement', engagementId],
        queryFn: async () => {
            const { data } = await api.get<EngagementIntelInfraLinks>(
                `/engagements/${engagementId}/intel-infra-links`
            );
            return data;
        },
        enabled: enabled && !!engagementId,
        staleTime: 30_000,
    });
}

// ── Linking ─────────────────────────────────────────────────────

export function useLinkIntel() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ itemId, entityType, entityId }: { itemId: string; entityType: string; entityId: string }) => {
            await api.post(`/intel/items/${itemId}/links/${entityType}/${entityId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-by-entity'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] });
        },
    });
}

export function useUnlinkIntel() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ itemId, entityType, entityId }: { itemId: string; entityType: string; entityId: string }) => {
            await api.delete(`/intel/items/${itemId}/links/${entityType}/${entityId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-by-entity'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] });
        },
    });
}

// ── Attachments ─────────────────────────────────────────────────

export function useUploadIntelAttachment() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ itemId, files }: { itemId: string; files: File[] }) => {
            const formData = new FormData();
            files.forEach(f => formData.append('files', f));
            const { data } = await api.post<IntelAttachment[]>(`/intel/items/${itemId}/attachments`, formData, {
                headers: { 'Content-Type': 'multipart/form-data' },
            });
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
        },
    });
}

export function useDeleteIntelAttachment() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ itemId, attachmentId }: { itemId: string; attachmentId: string }) => {
            await api.delete(`/intel/items/${itemId}/attachments/${attachmentId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
        },
    });
}

// ── Feeds ───────────────────────────────────────────────────────

export function useIntelFeeds() {
    const canView = useGlobalPermission('intel_view');
    return useQuery({
        queryKey: ['intel-feeds'],
        queryFn: async () => {
            const { data } = await api.get<IntelFeed[]>('/intel/feeds');
            return data;
        },
        enabled: canView,
        staleTime: 60_000,
    });
}

type IntelFeedInput = { name: string; url: string; feed_type?: string; enabled?: boolean; verify_tls?: boolean };

export function useCreateIntelFeed() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (feed: IntelFeedInput) => {
            const { data } = await api.post<IntelFeed>('/intel/feeds', feed);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-feeds'] });
        },
    });
}

export function useUpdateIntelFeed() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, feed }: { id: string; feed: Partial<IntelFeedInput> }) => {
            const { data } = await api.put<IntelFeed>(`/intel/feeds/${id}`, feed);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-feeds'] });
        },
    });
}

export function useDeleteIntelFeed() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/intel/feeds/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-feeds'] });
        },
    });
}

// ── Settings ────────────────────────────────────────────────────

export interface IntelSettings {
    /** Days after review before an unlinked REVIEWED / DISMISSED feed item is deleted; 0 = off. */
    retention_days: number;
}

export function useIntelSettings(enabled: boolean = true) {
    const canView = useGlobalPermission('intel_view');
    return useQuery({
        queryKey: ['intel-settings'],
        queryFn: async () => {
            const { data } = await api.get<IntelSettings>('/intel/settings');
            return data;
        },
        enabled: enabled && canView,
        staleTime: 60_000,
    });
}

export function useUpdateIntelSettings() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (settings: IntelSettings) => {
            const { data } = await api.put<IntelSettings>('/intel/settings', settings);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-settings'] });
        },
    });
}

export function useRefreshFeeds() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async () => {
            const { data } = await api.post<{ new_items: number; feeds_processed: number }>('/intel/feeds/refresh');
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['intel-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-feeds'] });
        },
    });
}
