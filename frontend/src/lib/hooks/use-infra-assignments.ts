import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { useGlobalPermission } from './use-permissions';

// ── Types ───────────────────────────────────────────────────────

/** One server or domain used by one engagement (schemas/infra_domain.py
 *  InfraAssignmentResponse). Lists only include engagements you can view. */
export interface InfraAssignment {
    id: string;
    infra_item_id?: string | null;
    domain_id?: string | null;
    kind: 'server' | 'domain';
    target_name: string;
    /** Server: its infra type. Domain: its status. */
    target_type?: string | null;
    engagement_id: string;
    engagement_name?: string | null;
    client_id?: string | null;
    client_name?: string | null;
    purpose?: string | null;
    started_on: string;          // YYYY-MM-DD
    ended_on?: string | null;    // YYYY-MM-DD
    is_active: boolean;
    notes?: string | null;
    created_by?: string | null;
    created_by_username?: string | null;
    created_at: string;
    updated_at: string;
}

export interface InfraAssignmentCreate {
    infra_item_id?: string;
    domain_id?: string;
    engagement_id: string;
    purpose?: string | null;
    started_on: string;
    ended_on?: string | null;
    notes?: string | null;
    /** Acknowledges a burned / same-client warning (the first try answers 409). */
    confirm?: boolean;
}

export interface InfraAssignmentWarning {
    code: 'domain_burned' | 'domain_used_for_client' | string;
    msg: string;
    engagement_count?: number;
}

export interface EngagementInfrastructure {
    engagement_id: string;
    servers: InfraAssignment[];
    domains: InfraAssignment[];
}

export type InfraAssignmentTarget = { kind: 'server'; id: string } | { kind: 'domain'; id: string };

/** The warnings of a 409 ``confirm_required`` answer, or null for any other error. */
export function assignmentWarnings(err: unknown): InfraAssignmentWarning[] | null {
    const resp = (err as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response;
    const detail = resp?.data?.detail as { code?: string; warnings?: InfraAssignmentWarning[] } | undefined;
    if (resp?.status === 409 && detail?.code === 'confirm_required' && Array.isArray(detail.warnings)) {
        return detail.warnings;
    }
    return null;
}

// ── Queries ─────────────────────────────────────────────────────

/** A server's or domain's usage history. */
export function useInfraHistory(target: InfraAssignmentTarget | null) {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        queryKey: ['infra-assignments', target?.kind, target?.id],
        enabled: !!target && canView,
        staleTime: 30_000,
        queryFn: async () => {
            if (!target) return [];
            const path = target.kind === 'server'
                ? `/infra/items/${target.id}/assignments`
                : `/infra/domains/${target.id}/assignments`;
            return (await api.get<InfraAssignment[]>(path)).data;
        },
    });
}

/** The servers and domains assigned to an engagement (infra_view + engagement_view). */
export function useEngagementInfrastructure(engagementId: string | undefined) {
    const canView = useGlobalPermission('infra_view');
    return useQuery({
        queryKey: ['infra-assignments', 'engagement', engagementId],
        enabled: !!engagementId && canView,
        staleTime: 30_000,
        queryFn: async () => (await api.get<EngagementInfrastructure>(`/infra/engagements/${engagementId}`)).data,
    });
}

// ── Mutations ───────────────────────────────────────────────────

/** An assignment change moves the history, and the usage shown on the
 *  server / domain lists and in the summary strip. */
function invalidateUsage(qc: ReturnType<typeof useQueryClient>) {
    qc.invalidateQueries({ queryKey: ['infra-assignments'] });
    qc.invalidateQueries({ queryKey: ['infra-items'] });
    qc.invalidateQueries({ queryKey: ['infra-domains'] });
    qc.invalidateQueries({ queryKey: ['infra-summary'] });
}

export function useCreateInfraAssignment() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: InfraAssignmentCreate) =>
            (await api.post<InfraAssignment>('/infra/assignments', body)).data,
        onSuccess: () => invalidateUsage(qc),
    });
}

export function useEndInfraAssignment() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ended_on }: { id: string; ended_on?: string }) =>
            (await api.post<InfraAssignment>(`/infra/assignments/${id}/end`, ended_on ? { ended_on } : {})).data,
        onSuccess: () => invalidateUsage(qc),
    });
}

export function useDeleteInfraAssignment() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/infra/assignments/${id}`); },
        onSuccess: () => invalidateUsage(qc),
    });
}
