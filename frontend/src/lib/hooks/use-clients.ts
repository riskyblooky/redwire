import { useQuery, useMutation, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { Client, ClientType } from '../types';
import {
    useConfigurableTypes, useCreateConfigurableType, useUpdateConfigurableType, useDeleteConfigurableType,
} from './use-configurable-types';

// ============ Client Types ============
// The 'client' category of the configurable types (writes need manage_clients).

export const useClientTypes = (enabled: boolean = true) =>
    useConfigurableTypes('client', enabled) as UseQueryResult<ClientType[]>;
export const useCreateClientType = () => useCreateConfigurableType('client');
export const useUpdateClientType = () => useUpdateConfigurableType('client');
export const useDeleteClientType = () => useDeleteConfigurableType('client');

// ============ Clients ============

export function useClients(enabled: boolean = true) {
    return useQuery({
        queryKey: ['clients'],
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<Client>>('/clients');
            return data.items;
        },
        enabled,
        staleTime: 30_000,
    });
}

export function useClientTree() {
    return useQuery({
        queryKey: ['clients', 'tree'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<Client[]>('/clients/tree');
            return data;
        },
    });
}

export function useCreateClient() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (payload: {
            name: string;
            description?: string | null;
            client_type_id?: string | null;
            parent_id?: string | null;
            contact_name?: string | null;
            contact_email?: string | null;
            notes?: string | null;
        }) => {
            const { data } = await api.post<Client>('/clients', payload);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['clients'] });
        },
    });
}

export function useUpdateClient() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...payload }: {
            id: string;
            name?: string;
            description?: string | null;
            client_type_id?: string | null;
            parent_id?: string | null;
            contact_name?: string | null;
            contact_email?: string | null;
            notes?: string | null;
        }) => {
            const { data } = await api.put<Client>(`/clients/${id}`, payload);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['clients'] });
        },
    });
}

export function useDeleteClient() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/clients/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['clients'] });
        },
    });
}

export function useReorderClients() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (items: { id: string; sort_order: number; parent_id?: string | null }[]) => {
            await api.post('/clients/reorder', { items });
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['clients'] });
        },
    });
}


// ============ Client Access ============

export interface ClientAccessUser {
    user_id: string;
    username: string;
    full_name: string | null;
    email: string;
    profile_photo: string | null;
    granted_at: string | null;
}

export function useClientAccess(clientId: string | null) {
    return useQuery<ClientAccessUser[]>({
        queryKey: ['clients', clientId, 'access'],
        queryFn: async () => {
            const { data } = await api.get<ClientAccessUser[]>(`/clients/${clientId}/access`);
            return data;
        },
        enabled: !!clientId,
        staleTime: 30_000,
    });
}

export function useGrantClientAccess() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ clientId, userId }: { clientId: string; userId: string }) => {
            await api.post(`/clients/${clientId}/access`, { user_id: userId });
        },
        onSuccess: (_data, vars) => {
            queryClient.invalidateQueries({ queryKey: ['clients', vars.clientId, 'access'] });
        },
    });
}

export function useRevokeClientAccess() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ clientId, userId }: { clientId: string; userId: string }) => {
            await api.delete(`/clients/${clientId}/access/${userId}`);
        },
        onSuccess: (_data, vars) => {
            queryClient.invalidateQueries({ queryKey: ['clients', vars.clientId, 'access'] });
        },
    });
}


// ============ Stats / Trends / Engagement comparison ============

export interface EngagementSummary {
    id: string;
    name: string;
    status: string;
    engagement_type: string | null;
    client_id: string | null;
    client_name: string | null;
    start_date: string | null;
    end_date: string | null;
    finding_count: number;
    findings_by_severity: Record<string, number>;
    findings_by_status: Record<string, number>;
    open_findings: number;
    closed_findings: number;
    mttr_days: number | null;
}

export interface ClientStats {
    client_id: string;
    include_descendants: boolean;
    engagement_count: number;
    engagements_by_status: Record<string, number>;
    finding_count: number;
    findings_by_severity: Record<string, number>;
    findings_by_status: Record<string, number>;
    open_findings: number;
    closed_findings: number;
    mttr_days: number | null;
    first_engagement_at: string | null;
    last_engagement_at: string | null;
}

export interface EngagementCompare {
    a: EngagementSummary;
    b: EngagementSummary;
    delta: {
        finding_count: number;
        open_findings: number;
        closed_findings: number;
        by_severity: Record<string, number>;
        mttr_days: number | null;
    };
}

export function useClientStats(clientId: string | null, includeDescendants = true) {
    return useQuery({
        queryKey: ['clients', clientId, 'stats', includeDescendants],
        queryFn: async () => {
            const { data } = await api.get<ClientStats>(`/clients/${clientId}/stats`, {
                params: { include_descendants: includeDescendants },
            });
            return data;
        },
        enabled: !!clientId,
        staleTime: 30_000,
    });
}

export function useClientEngagements(clientId: string | null, includeDescendants = true) {
    return useQuery({
        queryKey: ['clients', clientId, 'engagements-summary', includeDescendants],
        queryFn: async () => {
            const { data } = await api.get<EngagementSummary[]>(`/clients/${clientId}/engagements`, {
                params: { include_descendants: includeDescendants },
            });
            return data;
        },
        enabled: !!clientId,
        staleTime: 30_000,
    });
}

export function useCompareEngagements(a: string | null, b: string | null) {
    return useQuery({
        queryKey: ['engagements', 'compare', a, b],
        queryFn: async () => {
            const { data } = await api.get<EngagementCompare>('/engagements/compare/summary', {
                params: { a, b },
            });
            return data;
        },
        enabled: !!a && !!b && a !== b,
        staleTime: 30_000,
    });
}



// ============ Analytics (GET /clients/{id}/analytics) ============

export type AgeingBucketKey = 'lt_30' | '30_90' | '90_180' | 'gt_180';

export interface ClientAnalytics {
    client_id: string;
    include_descendants: boolean;
    /** YYYY-MM-DD: the monthly series' range. */
    range_start: string;
    range_end: string;
    remediation: {
        /** Findings not in an excluded status. */
        counted: number;
        fixed: number;
        resolved: number;
        open: number;
        /** Fixed ÷ counted, percent; null with nothing counted. */
        remediation_rate: number | null;
        mttr_days: number | null;
        mttr_by_severity: { severity: string; mttr_days: number | null; count: number }[];
        ageing: { bucket: AgeingBucketKey; label: string; by_severity: Record<string, number>; total: number }[];
        per_engagement: {
            engagement_id: string;
            name: string;
            start_date: string | null;
            counted: number;
            fixed: number;
            resolved: number;
            remediation_rate: number | null;
            mttr_days: number | null;
        }[];
    };
    monthly: {
        /** YYYY-MM */
        month: string;
        opened: number;
        closed: number;
        /** Open at month end. */
        backlog: number;
        critical_high_backlog: number;
        critical_high_share: number | null;
    }[];
    detection: {
        engagements: (DetectionCounts & { engagement_id: string; name: string; start_date: string | null })[];
        overall: DetectionCounts;
    };
    recurring: RecurringFinding[];
    /** Groups before the server's cap. */
    recurring_total: number;
    /** Finding history: what engagements recorded about earlier findings (links, verifications). */
    repeat: ClientRepeatFindings;
}

/** A finding in a repeat chain: one per engagement, oldest first. */
export interface RepeatChainEntry {
    engagement_id: string;
    name: string;
    start_date: string | null;
    finding_id: string;
    title: string;
    report_number: string | null;
    severity: string;
    status: string;
    status_label: string;
    open: boolean;
    /** How it was linked to the one before it; null for the first. */
    relation: 'STILL_OPEN' | 'REFOUND' | 'PARTIALLY_FIXED' | null;
}

export interface RepeatChain {
    key: string;
    title: string;
    severity: string;
    engagement_count: number;
    /** Engagements in the chain the caller can't open (left out of entries). */
    hidden_engagements: number;
    still_open: boolean;
    regressed: boolean;
    entries: RepeatChainEntry[];
}

export interface ClientRepeatFindings {
    counts: { still_open: number; refound: number; partially_fixed: number; related: number; fixed: number;
        not_tested: number; repeat: number };
    per_engagement: { engagement_id: string; name: string; start_date: string | null; repeat: number; fixed: number;
        not_tested: number }[];
    chains: RepeatChain[];
    chains_total: number;
}

export interface DetectionCounts {
    total: number;
    executed: number;
    detected: number;
    partial: number;
    missed: number;
    not_assessed: number;
    assessed: number;
    /** Detected ÷ assessed, percent. */
    detection_rate: number | null;
}

export interface RecurringFinding {
    key: string;
    group_by: 'template' | 'title';
    template_id: string | null;
    title: string;
    severity: string;
    engagement_count: number;
    still_open: boolean;
    engagements: {
        engagement_id: string;
        name: string;
        start_date: string | null;
        status: string;
        status_label: string;
        open: boolean;
        finding_count: number;
    }[];
}

/** Range of the monthly series; omit both for the server default (the last 12 months). */
export interface AnalyticsRange {
    from?: string;
    to?: string;
}

export function useClientAnalytics(clientId: string | null, includeDescendants = true, range: AnalyticsRange = {}) {
    return useQuery({
        queryKey: ['clients', clientId, 'analytics', includeDescendants, range.from ?? null, range.to ?? null],
        queryFn: async () => {
            const { data } = await api.get<ClientAnalytics>(`/clients/${clientId}/analytics`, {
                params: { include_descendants: includeDescendants, from: range.from, to: range.to },
            });
            return data;
        },
        enabled: !!clientId,
        staleTime: 30_000,
    });
}
