import { useMemo } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import {
    buildFindingStatuses, DEFAULT_STATUSES,
    type FindingReportGroup, type FindingStatusDef, type FindingStatusRole, type FindingStatuses,
} from '../finding-status';

export type { FindingStatusDef, FindingStatusRole, FindingStatuses, FindingReportGroup };

export interface FindingStatusRoleInfo {
    role: FindingStatusRole;
    description: string;
    /** Enforces a security control: a status holding it can't be deleted. */
    security: boolean;
    /** Must be held by at least one status. */
    required: boolean;
    cardinality: 'one' | 'at_most_one' | 'any';
}

export interface FindingStatusCatalog {
    statuses: FindingStatusDef[];
    roles: FindingStatusRoleInfo[];
    report_groups: FindingReportGroup[];
}

export interface FindingStatusInput {
    key?: string;
    label?: string;
    color?: string;
    roles?: FindingStatusRole[];
    report_group?: FindingReportGroup;
}

const KEY = ['finding-statuses'];

/** The configured statuses with the role catalog (admin page). */
export function useFindingStatusCatalog() {
    return useQuery({
        queryKey: KEY,
        queryFn: async () => (await api.get<FindingStatusCatalog>('/finding-statuses')).data,
        staleTime: 60_000,
    });
}

/** The configured finding statuses, with role / label / colour lookups. The
 *  built-in defaults stand in until the list has loaded. */
export function useFindingStatuses(): FindingStatuses {
    const { data } = useFindingStatusCatalog();
    return useMemo(() => (data ? buildFindingStatuses(data.statuses) : DEFAULT_STATUSES), [data]);
}

function useStatusMutation<V>(fn: (v: V) => Promise<unknown>) {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: fn,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: KEY });
            // Labels and colours show on every finding list, chart and report preview.
            qc.invalidateQueries({ queryKey: ['findings'] });
            qc.invalidateQueries({ queryKey: ['analytics'] });
        },
    });
}

export function useCreateFindingStatus() {
    return useStatusMutation(async (body: FindingStatusInput & { label: string }) =>
        (await api.post<FindingStatusDef>('/finding-statuses', body)).data);
}

export function useUpdateFindingStatus() {
    return useStatusMutation(async ({ key, ...body }: FindingStatusInput & { key: string }) =>
        (await api.put<FindingStatusDef>(`/finding-statuses/${encodeURIComponent(key)}`, body)).data);
}

export function useReorderFindingStatuses() {
    return useStatusMutation(async (keys: string[]) =>
        (await api.put<FindingStatusDef[]>('/finding-statuses/order', { keys })).data);
}

export function useDeleteFindingStatus() {
    return useStatusMutation(async ({ key, moveTo }: { key: string; moveTo?: string }) => {
        await api.delete(`/finding-statuses/${encodeURIComponent(key)}`, { params: moveTo ? { move_to: moveTo } : undefined });
    });
}
