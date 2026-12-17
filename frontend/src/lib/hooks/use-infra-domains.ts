import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { serializeListQuery } from '@/lib/fetch-page';
import { fetchAllPages } from '@/lib/fetch-all';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { useGlobalPermission } from './use-permissions';
import type { CostPeriod, InfraUsage } from './use-infra';

// ── Types ───────────────────────────────────────────────────────

export type InfraDomainStatus = 'AVAILABLE' | 'IN_USE' | 'BURNED' | 'EXPIRED' | 'RETIRED';

export interface InfraDomainServerRef {
    id: string;
    name: string;
    infra_type: string;
    status: string;
    ip_address?: string | null;
    hostname?: string | null;
}

export interface DnsRecords {
    A: string[];
    AAAA: string[];
    CNAME: string[];
}

export interface DnsCheckResult {
    records: DnsRecords;
    matches_linked_servers: boolean;
    linked_addresses: string[];
    unmatched_addresses: string[];
    errors: Record<string, string>;
    checked_at: string;
}

export interface InfraDomain {
    id: string;
    name: string;
    registrar?: string | null;
    purchased_on?: string | null;   // YYYY-MM-DD
    expires_on?: string | null;     // YYYY-MM-DD
    auto_renew: boolean;
    status: InfraDomainStatus;
    burned_on?: string | null;
    burned_reason?: string | null;
    categorisation?: string | null;
    health_notes?: string | null;
    dns_provider?: string | null;
    notes?: string | null;
    last_dns_check_at?: string | null;
    last_dns_check_result?: DnsCheckResult | null;
    last_expiry_notice_days?: number | null;
    cost_amount?: number | null;
    cost_period?: CostPeriod | null;
    /** cost_amount as a monthly run rate (yearly / 12; none for one-time). */
    monthly_cost?: number | null;
    /** Filled in on list and detail reads. */
    usage?: InfraUsage | null;
    servers: InfraDomainServerRef[];
    created_by?: string | null;
    created_by_username?: string | null;
    created_at: string;
    updated_at: string;
}

/** POST /infra/domains and PUT /infra/domains/{id} body (schemas/infra_domain.py).
 *  On update only the fields sent change; null clears an optional one;
 *  server_ids replaces the linked servers. */
export interface InfraDomainWrite {
    name?: string;
    registrar?: string | null;
    purchased_on?: string | null;
    expires_on?: string | null;
    auto_renew?: boolean;
    status?: InfraDomainStatus;
    burned_on?: string | null;
    burned_reason?: string | null;
    categorisation?: string | null;
    health_notes?: string | null;
    dns_provider?: string | null;
    notes?: string | null;
    cost_amount?: number | null;
    cost_period?: CostPeriod | null;
    server_ids?: string[];
}

export interface InfraSettings {
    dns_check_enabled: boolean;
    /** ISO 4217 code every infra cost is in. */
    currency: string;
}

/** POST /infra/domains/bulk-add body: pasted names plus fields for each. */
export interface InfraDomainBulkAdd {
    text: string;
    registrar?: string | null;
    purchased_on?: string | null;
    expires_on?: string | null;
    auto_renew?: boolean;
    status?: InfraDomainStatus;
    dns_provider?: string | null;
    cost_amount?: number | null;
    cost_period?: CostPeriod | null;
}

export interface InfraDomainBulkAddResult {
    created: InfraDomain[];
    existing: string[];
    duplicates: string[];
    invalid: { value: string; error: string }[];
}

// ── Queries ─────────────────────────────────────────────────────

export function useInfraDomains(params: {
    q?: string;
    /** One status or several (repeated query keys). */
    status?: string | string[];
    expiring_within?: number;
    usage?: 'in_use' | 'idle';
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    limit?: number;
    skip?: number;
} = {}, enabled: boolean = true) {
    // Gated on infra_view (the API's check): no request that can only 403.
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        enabled: enabled && canView,
        queryKey: ['infra-domains', params],
        staleTime: 30_000,
        placeholderData: (prev) => prev,
        queryFn: async () => {
            const { data } = await api.get<{ items: InfraDomain[]; total: number }>('/infra/domains', {
                params, paramsSerializer: { serialize: serializeListQuery },
            });
            return data;
        },
    });
}

/** Every domain, by name, page by page (pickers: one page stopped at the
 *  endpoint's cap, so domains past it couldn't be picked). */
export function useAllInfraDomains(enabled: boolean = true) {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        enabled: enabled && canView,
        queryKey: ['infra-domains', 'all'],
        staleTime: 30_000,
        queryFn: () => fetchAllPages<InfraDomain>('/infra/domains', { sort_by: 'name' }, LIST_ROW_CAPS.infraDomains.max),
    });
}

export function useInfraDomain(id: string) {
    return useQuery({
        queryKey: ['infra-domains', id],
        queryFn: async () => (await api.get<InfraDomain>(`/infra/domains/${id}`)).data,
        enabled: !!id,
    });
}

export function useInfraSettings() {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        queryKey: ['infra-settings'],
        queryFn: async () => (await api.get<InfraSettings>('/infra/settings')).data,
        enabled: canView,
        staleTime: 60_000,
    });
}

// ── Mutations ───────────────────────────────────────────────────

export function useCreateInfraDomain() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: InfraDomainWrite & { name: string }) =>
            (await api.post<InfraDomain>('/infra/domains', body)).data,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['infra-domains'] });
            qc.invalidateQueries({ queryKey: ['infra-summary'] });
        },
    });
}

/** Add many domains from a pasted list (infra_create, up to 200). */
export function useBulkAddInfraDomains() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: InfraDomainBulkAdd) =>
            (await api.post<InfraDomainBulkAddResult>('/infra/domains/bulk-add', body)).data,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['infra-domains'] });
            qc.invalidateQueries({ queryKey: ['infra-summary'] });
        },
    });
}

export function useUpdateInfraDomain() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...body }: { id: string } & InfraDomainWrite) =>
            (await api.put<InfraDomain>(`/infra/domains/${id}`, body)).data,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['infra-domains'] });
            qc.invalidateQueries({ queryKey: ['infra-summary'] });
            qc.invalidateQueries({ queryKey: ['infra-items'] }); // a server's detail lists its domains
            qc.invalidateQueries({ queryKey: ['infra-assignments'] }); // rows show the domain's status
        },
    });
}

export function useDeleteInfraDomain() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/infra/domains/${id}`); },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['infra-domains'] });
            qc.invalidateQueries({ queryKey: ['infra-summary'] });
            qc.invalidateQueries({ queryKey: ['infra-assignments'] });
        },
    });
}

export function useDnsCheckDomain() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => (await api.post<DnsCheckResult>(`/infra/domains/${id}/dns-check`)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: ['infra-domains'] }),
    });
}

export function useUpdateInfraSettings() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: Partial<InfraSettings>) => (await api.put<InfraSettings>('/infra/settings', body)).data,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['infra-settings'] });
            qc.invalidateQueries({ queryKey: ['infra-summary'] });
        },
    });
}
