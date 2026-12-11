import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { useGlobalPermission } from './use-permissions';

// ── Types ───────────────────────────────────────────────────────

export type InfraType = 'VPS' | 'C2' | 'REDIRECTOR' | 'PROXY' | 'PHISHING' | 'JUMPBOX' | 'OTHER';
export type InfraStatus = 'ACTIVE' | 'DECOMMISSIONED' | 'STANDBY';

export interface InfraItem {
    id: string;
    name: string;
    infra_type: InfraType;
    status: InfraStatus;
    ip_address?: string;
    internal_ip?: string;
    hostname?: string;
    provider?: string;
    region?: string;
    os?: string;
    point_of_presence?: string;
    notes?: string;
    created_by?: string;
    created_at: string;
    updated_at: string;
}

import type { LinkedEntity } from '@/lib/types';
export type { LinkedEntity };

/** PUT /infra/items/{id} body (schemas/infra.py InfraItemUpdate): only the fields sent change; null clears. */
export interface InfraItemUpdate {
    name?: string;
    infra_type?: string;
    status?: string;
    ip_address?: string | null;
    internal_ip?: string | null;
    hostname?: string | null;
    provider?: string | null;
    region?: string | null;
    os?: string | null;
    point_of_presence?: string | null;
    notes?: string | null;
}

export interface InfraItemDetail extends InfraItem {
    linked_findings: LinkedEntity[];
    linked_testcases: LinkedEntity[];
    linked_notes: LinkedEntity[];
    linked_count: number;
}

// ── Queries ─────────────────────────────────────────────────────

export function useInfraItems(params: {
    q?: string;
    infra_type?: string;
    status?: string;
    limit?: number;
    skip?: number;
} = {}, enabled: boolean = true) {
    // Gated on infra_view (the API's check): no request that can only 403.
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        enabled: enabled && canView,
        queryKey: ['infra-items', params],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<{ items: InfraItem[]; total: number }>('/infra/items', { params });
            return data;
        },
    });
}

export function useInfraItem(id: string) {
    return useQuery({
        queryKey: ['infra-items', id],
        queryFn: async () => {
            const { data } = await api.get<InfraItemDetail>(`/infra/items/${id}`);
            return data;
        },
        enabled: !!id,
    });
}

export function useInfraByEntity(entityType: 'finding' | 'testcase' | 'note', entityId: string) {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        queryKey: ['infra-by-entity', entityType, entityId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<InfraItem[]>('/infra/by-entity', {
                params: { entity_type: entityType, entity_id: entityId },
            });
            return data;
        },
        enabled: !!entityId && canView,
    });
}

// ── Mutations ───────────────────────────────────────────────────

export function useCreateInfraItem() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (item: {
            name: string;
            infra_type?: string;
            status?: string;
            ip_address?: string | null;
            internal_ip?: string | null;
            hostname?: string | null;
            provider?: string | null;
            region?: string | null;
            os?: string | null;
            point_of_presence?: string | null;
            notes?: string | null;
        }) => {
            const { data } = await api.post<InfraItem>('/infra/items', item);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
        },
    });
}

export function useUpdateInfraItem() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...updates }: { id: string } & InfraItemUpdate) => {
            const { data } = await api.put<InfraItem>(`/infra/items/${id}`, updates);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] }); // findings / test cases show linked names
        },
    });
}

export function useDeleteInfraItem() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/infra/items/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] }); // findings / test cases show linked names
        },
    });
}

// ── Linking ─────────────────────────────────────────────────────

export function useLinkInfra() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ itemId, entityType, entityId }: { itemId: string; entityType: string; entityId: string }) => {
            await api.post(`/infra/items/${itemId}/links/${entityType}/${entityId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
            queryClient.invalidateQueries({ queryKey: ['infra-by-entity'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] });
        },
    });
}

export function useUnlinkInfra() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ itemId, entityType, entityId }: { itemId: string; entityType: string; entityId: string }) => {
            await api.delete(`/infra/items/${itemId}/links/${entityType}/${entityId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
            queryClient.invalidateQueries({ queryKey: ['infra-by-entity'] });
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] });
        },
    });
}
