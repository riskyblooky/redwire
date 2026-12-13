import { useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { useEngagementViewGate } from './use-permissions';
import { invalidateLinkedLists } from './use-entity-links';
import { fetchAllPages } from '../fetch-all';
import { fetchPage } from '../fetch-page';

import { Asset, type AssetPort } from '../types';

export interface AssetCreate {
    custom_fields?: Record<string, unknown>;
    engagement_id: string;
    name: string;
    asset_type: string;
    identifier: string;
    description?: string;
    notes?: string;
    is_pwned?: boolean;
    is_scanned?: boolean;
    in_scope?: boolean;
}

export interface AssetUpdate {
    custom_fields?: Record<string, unknown>;
    id: string;
    engagement_id?: string;
    name?: string;
    asset_type?: string;
    identifier?: string;
    description?: string;
    notes?: string;
    is_pwned?: boolean;
    is_scanned?: boolean;
    in_scope?: boolean;
}

interface UseAssetsOptions {
    engagementId?: string;
    search?: string;
    port?: number;
    service?: string;
    version?: string;
    portState?: string;
    sortBy?: string;
    sortOrder?: string;
    skip?: number;
    limit?: number;
    enabled?: boolean;
}

// Fetch assets with optional filters
/** Query parameters of ``GET /assets`` for one server page. */
export interface AssetPageParams {
    /** One engagement (the engagement tabs) or several (the global list's filter). */
    engagement_id?: string | string[];
    /** Client ids; with include_descendants (default true) their sub-clients too. */
    client_id?: string[];
    include_descendants?: boolean;
    q?: string;
    port?: number;
    service?: string;
    version?: string;
    asset_type?: string[];
    in_scope?: boolean;
    is_scanned?: boolean;
    is_pwned?: boolean;
    created_by?: string[];
    created_after?: string;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
}

export function useAssetsPage(params: AssetPageParams, enabled: boolean = true) {
    const allowed = useEngagementViewGate(typeof params.engagement_id === 'string' ? params.engagement_id : undefined, 'asset_view');
    return useQuery({
        queryKey: ['assets', 'page', params],
        queryFn: () => fetchPage<Asset>('/assets', { ...params }),
        enabled: enabled && allowed,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

export interface AssetCreator { id: string; username: string; full_name?: string | null; profile_photo?: string | null }

/** The unfiltered total in scope and who created assets there. */
export function useAssetFacets(engagementId?: string) {
    const allowed = useEngagementViewGate(engagementId, 'asset_view');
    return useQuery({
        enabled: allowed,
        queryKey: ['assets', 'facets', engagementId ?? null],
        queryFn: async () => {
            const { data } = await api.get<{ total: number; creators: AssetCreator[] }>('/assets/facets', {
                params: engagementId ? { engagement_id: engagementId } : {},
            });
            return data;
        },
        staleTime: 30_000,
    });
}

export interface AssetLinkRef { id: string; title: string }
export interface EngagementAssetLinks {
    finding: Record<string, AssetLinkRef[]>;
    testcase: Record<string, AssetLinkRef[]>;
}

/**
 * The findings and test cases linked to each asset ({id, title}, keyed by
 * asset id), for the assets table's link tooltips, instead of downloading
 * every finding and test case. A finding / test-case mutation invalidates
 * only its own key, so this refetches when any of findings / testcases /
 * assets is invalidated (the maps used to be derived from those lists).
 */
export function useEngagementAssetLinks(engagementId: string) {
    const queryClient = useQueryClient();
    const queryKey = ['assets', 'links', engagementId];
    useEffect(() => {
        return queryClient.getQueryCache().subscribe((event) => {
            if (event.type !== 'updated' || event.action.type !== 'invalidate') return;
            const root = event.query.queryKey[0];
            if (root === 'findings' || root === 'testcases') {
                queryClient.invalidateQueries({ queryKey: ['assets', 'links', engagementId], exact: true });
            }
        });
    }, [queryClient, engagementId]);
    return useQuery<EngagementAssetLinks>({
        queryKey,
        queryFn: async () => {
            const { data } = await api.get<EngagementAssetLinks>(`/engagements/${engagementId}/asset-links`);
            return data;
        },
        enabled: !!engagementId,
        staleTime: 30_000,
    });
}

export function useAssets(engagementIdOrOptions?: string | UseAssetsOptions) {
    // Support both simple string and options object for backward compatibility
    const options: UseAssetsOptions = typeof engagementIdOrOptions === 'string'
        ? { engagementId: engagementIdOrOptions }
        : (engagementIdOrOptions ?? {});

    const { engagementId, search, port, service, version, portState, sortBy, sortOrder, skip, limit, enabled } = options;
    const allowed = useEngagementViewGate(engagementId, 'asset_view');

    const query = useQuery({
        enabled: (enabled ?? true) && allowed,
        queryKey: ['assets', { engagementId: engagementId ?? null, search, port, service, version, portState, sortBy, sortOrder, skip, limit }],
        queryFn: async () => {
            const params: Record<string, string> = {};
            if (engagementId) params.engagement_id = engagementId;
            if (search) params.q = search;
            if (port !== undefined) params.port = String(port);
            if (service) params.service = service;
            if (version) params.version = version;
            if (portState) params.port_state = portState;
            if (sortBy) params.sort_by = sortBy;
            if (sortOrder) params.sort_order = sortOrder;
            if (skip === undefined && limit === undefined) {
                // No page asked for: pickers and tabs want every asset (one
                // request stopped at the backend default of 100).
                const items = await fetchAllPages<Asset>('/assets', params);
                return { items, total: items.length };
            }
            if (skip !== undefined) params.skip = String(skip);
            if (limit !== undefined) params.limit = String(limit);
            const { data } = await api.get<{ items: Asset[]; total: number }>('/assets', { params });
            return data;
        },
        staleTime: 30_000,
    });

    return {
        ...query,
        data: query.data?.items ?? [],
        total: query.data?.total ?? 0,
    };
}

// Fetch single asset
export function useAsset(id: string) {
    return useQuery({
        queryKey: ['assets', id],
        queryFn: async () => {
            const { data } = await api.get<Asset>(`/assets/${id}`);
            return data;
        },
        enabled: !!id,
        staleTime: 30_000,
    });
}

// Create asset
export function useCreateAsset() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (asset: AssetCreate) => {
            const { data } = await api.post<Asset>('/assets', asset);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
        },
    });
}

// Update asset
export function useUpdateAsset() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, ...asset }: AssetUpdate) => {
            const { data } = await api.put<Asset>(`/assets/${id}`, asset);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['assets', data.id] });
            invalidateLinkedLists(queryClient, data.engagement_id); // vault / cleanup rows show linked asset names
        },
    });
}

// Delete asset
export function useDeleteAsset() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/assets/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
            // Vault items and cleanup artifacts list their linked assets.
            invalidateLinkedLists(queryClient);
        },
    });
}

// Import assets from file
export interface ImportResult {
    created: number;
    skipped: number;
    ports_added: number;
    errors: string[];
}

export function useImportAssets() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ file, engagementId }: { file: File; engagementId: string }) => {
            const formData = new FormData();
            formData.append('file', file);
            formData.append('engagement_id', engagementId);
            const { data } = await api.post<ImportResult>('/assets/import', formData, {
                headers: { 'Content-Type': 'multipart/form-data' },
            });
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
        },
    });
}

// Add port to asset
export function useAddAssetPort() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ assetId, ...portData }: {
            assetId: string;
            port_number: number;
            protocol: 'TCP' | 'UDP';
            service_name?: string;
            state?: 'OPEN' | 'CLOSED' | 'FILTERED';
            version?: string;
        }) => {
            const { data } = await api.post<AssetPort>(`/assets/${assetId}/ports`, portData);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
        },
    });
}

// Delete port from asset
export function useDeleteAssetPort() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ assetId, portId }: { assetId: string; portId: string }) => {
            await api.delete(`/assets/${assetId}/ports/${portId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
        },
    });
}

// Update port on asset
export function useUpdateAssetPort() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ assetId, portId, ...portData }: {
            assetId: string;
            portId: string;
            port_number?: number;
            protocol?: 'TCP' | 'UDP';
            service_name?: string | null;  // null clears
            state?: 'OPEN' | 'CLOSED' | 'FILTERED';
            version?: string | null;
        }) => {
            const { data } = await api.put<AssetPort>(`/assets/${assetId}/ports/${portId}`, portData);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['assets'] });
        },
    });
}

// Fetch distinct ports and services for filter dropdowns
export function useAssetPortFilters(engagementId?: string) {
    return useQuery({
        queryKey: ['assets', 'port-filters', engagementId ?? 'all'],  // under ['assets']: port edits refresh it
        queryFn: async () => {
            const params: Record<string, string> = {};
            if (engagementId) params.engagement_id = engagementId;
            const { data } = await api.get<{ ports: { port_number: number; protocol: string }[]; services: string[] }>('/assets/port-filters', { params });
            return data;
        },
        enabled: !!engagementId,
    });
}
