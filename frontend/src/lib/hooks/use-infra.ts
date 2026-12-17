import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { serializeListQuery } from '@/lib/fetch-page';
import { fetchAllPages } from '@/lib/fetch-all';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { useGlobalPermission } from './use-permissions';

// ── Types ───────────────────────────────────────────────────────

export type InfraType = 'VPS' | 'C2' | 'REDIRECTOR' | 'PROXY' | 'PHISHING' | 'JUMPBOX' | 'OTHER';
export type InfraStatus = 'ACTIVE' | 'STANDBY' | 'BURNED' | 'EXPIRED' | 'DECOMMISSIONED';
export type CostPeriod = 'MONTHLY' | 'YEARLY' | 'ONE_TIME';

/** A current assignment on an engagement you can view. */
export interface InfraUsageEngagement {
    assignment_id: string;
    engagement_id: string;
    engagement_name?: string | null;
    client_name?: string | null;
    purpose?: string | null;
    started_on: string;
    ended_on?: string | null;
}

/** Who is using a server / domain now (schemas/infra.py InfraUsage). Current
 *  assignments on engagements you can't view are only counted
 *  (restricted_count). Not in use: idle since the day after the last
 *  assignment ended, or since it was added. */
export interface InfraUsage {
    in_use: boolean;
    engagements: InfraUsageEngagement[];
    restricted_count: number;
    idle_since?: string | null;
    idle_days?: number | null;
}

/** Lifecycle + cost fields servers and domains share. */
export interface InfraLifecycle {
    expires_on?: string | null;      // YYYY-MM-DD
    auto_renew: boolean;
    burned_on?: string | null;
    burned_reason?: string | null;
    last_expiry_notice_days?: number | null;
    cost_amount?: number | null;
    cost_period?: CostPeriod | null;
    /** cost_amount as a monthly run rate (yearly / 12; none for one-time). */
    monthly_cost?: number | null;
    /** Filled in on list and detail reads. */
    usage?: InfraUsage | null;
}

export interface InfraItem extends InfraLifecycle {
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
    expires_on?: string | null;
    auto_renew?: boolean;
    burned_on?: string | null;
    burned_reason?: string | null;
    cost_amount?: number | null;
    cost_period?: CostPeriod | null;
}

export interface InfraServerDomainRef {
    id: string;
    name: string;
    status: string;
    expires_on?: string | null;
}

export interface InfraKindSummary {
    total: number;
    in_use: number;
    idle: number;
    burned: number;
    expiring_30: number;
}

/** GET /infra/summary: the Infrastructure page's summary strip. */
export interface InfraSummary {
    currency: string;
    servers: InfraKindSummary;
    domains: InfraKindSummary;
    monthly_spend: number;
    idle_monthly_spend: number;
}

export type InfraBulkKind = 'server' | 'domain';
export type InfraBulkActionName = 'set_status' | 'burn' | 'end_assignments';

export interface InfraBulkResult {
    action: InfraBulkActionName;
    updated: number;
    unchanged: number;
    ended_assignments: number;
    skipped: { id: string; name: string; reason: string }[];
}

export interface InfraItemDetail extends InfraItem {
    domains: InfraServerDomainRef[];
    linked_findings: LinkedEntity[];
    linked_testcases: LinkedEntity[];
    linked_notes: LinkedEntity[];
    linked_count: number;
}

// ── Queries ─────────────────────────────────────────────────────

export function useInfraItems(params: {
    q?: string;
    infra_type?: string;
    /** One status or several (repeated query keys). */
    status?: string | string[];
    usage?: 'in_use' | 'idle';
    expiring_within?: number;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    limit?: number;
    skip?: number;
} = {}, enabled: boolean = true) {
    // Gated on infra_view (the API's check): no request that can only 403.
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        enabled: enabled && canView,
        queryKey: ['infra-items', params],
        staleTime: 30_000,
        placeholderData: (prev) => prev,
        queryFn: async () => {
            const { data } = await api.get<{ items: InfraItem[]; total: number }>('/infra/items', {
                params, paramsSerializer: { serialize: serializeListQuery },
            });
            return data;
        },
    });
}

/** Every server, by name, page by page (pickers: one page stopped at the
 *  endpoint's cap, so servers past it couldn't be picked). */
export function useAllInfraItems(enabled: boolean = true) {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        enabled: enabled && canView,
        queryKey: ['infra-items', 'all'],
        staleTime: 30_000,
        queryFn: () => fetchAllPages<InfraItem>('/infra/items', { sort_by: 'name' }, LIST_ROW_CAPS.infraServers.max),
    });
}

/** Counts and spend for the summary strip (servers and domains). */
export function useInfraSummary() {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        enabled: canView,
        queryKey: ['infra-summary'],
        staleTime: 30_000,
        queryFn: async () => (await api.get<InfraSummary>('/infra/summary')).data,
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
            expires_on?: string | null;
            auto_renew?: boolean;
            burned_on?: string | null;
            burned_reason?: string | null;
            cost_amount?: number | null;
            cost_period?: CostPeriod | null;
        }) => {
            const { data } = await api.post<InfraItem>('/infra/items', item);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
            queryClient.invalidateQueries({ queryKey: ['infra-summary'] });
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
            queryClient.invalidateQueries({ queryKey: ['infra-summary'] });
            queryClient.invalidateQueries({ queryKey: ['infra-domains'] }); // domains show linked server names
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
            queryClient.invalidateQueries({ queryKey: ['infra-summary'] });
            queryClient.invalidateQueries({ queryKey: ['infra-domains'] }); // domains show linked server names
            queryClient.invalidateQueries({ queryKey: ['intel-infra-links'] }); // findings / test cases show linked names
        },
    });
}

/** POST /infra/bulk: set status, burn, or end current assignments on up to
 *  200 servers or domains (infra_edit; ending also needs view of each
 *  assignment's engagement, others come back in `skipped`). */
export function useBulkInfraAction() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (body: {
            kind: InfraBulkKind;
            action: InfraBulkActionName;
            ids: string[];
            status?: string;
            burned_reason?: string;
            ended_on?: string;
        }) => (await api.post<InfraBulkResult>('/infra/bulk', body)).data,
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['infra-items'] });
            queryClient.invalidateQueries({ queryKey: ['infra-domains'] });
            queryClient.invalidateQueries({ queryKey: ['infra-assignments'] });
            queryClient.invalidateQueries({ queryKey: ['infra-summary'] });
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
