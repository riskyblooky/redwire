import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { useGlobalPermission } from './use-permissions';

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
    server_ids?: string[];
}

export interface InfraSettings {
    dns_check_enabled: boolean;
}

// ── Queries ─────────────────────────────────────────────────────

export function useInfraDomains(params: {
    q?: string;
    status?: string;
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
        queryKey: ['infra-domains', params],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<{ items: InfraDomain[]; total: number }>('/infra/domains', { params });
            return data;
        },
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
        onSuccess: () => qc.invalidateQueries({ queryKey: ['infra-domains'] }),
    });
}

export function useUpdateInfraDomain() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...body }: { id: string } & InfraDomainWrite) =>
            (await api.put<InfraDomain>(`/infra/domains/${id}`, body)).data,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['infra-domains'] });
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
        mutationFn: async (body: InfraSettings) => (await api.put<InfraSettings>('/infra/settings', body)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: ['infra-settings'] }),
    });
}
